"use strict";

const fs = require("fs");

const dbName = process.env.MONGO_DB;
const adminUser = process.env.MONGO_ADMIN_USER;
const adminPassword = process.env.MONGO_ADMIN_PASSWORD;
const writerUser = process.env.MONGO_WRITER_USER;
const writerPassword = process.env.MONGO_WRITER_PASSWORD;
const readerUser = process.env.MONGO_READER_USER;
const readerPassword = process.env.MONGO_READER_PASSWORD;

if (
  !dbName ||
  !adminUser ||
  !adminPassword ||
  !writerUser ||
  !writerPassword ||
  !readerUser ||
  !readerPassword
) {
  throw new Error("Missing required MongoDB environment variables.");
}

const SHARDS = [
  "shard1rs/shard1-a:27017,shard1-b:27017,shard1-c:27017",
  "shard2rs/shard2-a:27017,shard2-b:27017,shard2-c:27017",
  "shard3rs/shard3-a:27017,shard3-b:27017,shard3-c:27017",
];

const POLLUTANTS = [
  "pm2_5",
  "pm10",
  "nitrogen_dioxide",
  "ozone",
  "sulphur_dioxide",
  "carbon_monoxide",
];

const encUser = encodeURIComponent(adminUser);
const encPass = encodeURIComponent(adminPassword);
const mongosUri = `mongodb://${encUser}:${encPass}@mongos:27017/admin?authSource=admin&serverSelectionTimeoutMS=20000`;

print("[init-cluster] Connecting to mongos...");
const conn = new Mongo(mongosUri);
const adminDb = conn.getDB("admin");
const configDb = conn.getDB("config");
const appDb = conn.getDB(dbName);

function upsertUser(database, username, password, roles) {
  const existing = database.getUser(username);
  if (existing) {
    database.updateUser(username, { pwd: password, roles });
    print(`[init-cluster] Updated user '${username}' on '${database.getName()}'.`);
  } else {
    database.createUser({ user: username, pwd: password, roles });
    print(`[init-cluster] Created user '${username}' on '${database.getName()}'.`);
  }
}

function ensureCollection(database, name, validator) {
  const exists = database.getCollectionInfos({ name }).length > 0;
  if (!exists) {
    const res = database.createCollection(name, {
      validator,
      validationLevel: "strict",
      validationAction: "error",
    });
    if (res.ok !== 1) {
      throw new Error(`createCollection(${name}) failed: ${JSON.stringify(res)}`);
    }
    print(`[init-cluster] Created collection '${database.getName()}.${name}' with strict $jsonSchema.`);
  } else {
    const res = database.runCommand({
      collMod: name,
      validator,
      validationLevel: "strict",
      validationAction: "error",
    });
    if (res.ok !== 1) {
      throw new Error(`collMod(${name}) failed: ${JSON.stringify(res)}`);
    }
    print(`[init-cluster] Updated $jsonSchema validator on '${database.getName()}.${name}'.`);
  }
}

// 1. Add all 3 shards idempotently
const existingShardsRes = adminDb.runCommand({ listShards: 1 });
const existingShardIds = new Set((existingShardsRes.shards || []).map((s) => s._id));

for (const shardConnStr of SHARDS) {
  const shardId = shardConnStr.split("/")[0];
  if (existingShardIds.has(shardId)) {
    print(`[init-cluster] Shard '${shardId}' already registered.`);
    continue;
  }
  let added = false;
  for (let attempt = 1; attempt <= 5; attempt++) {
    try {
      const res = adminDb.runCommand({ addShard: shardConnStr });
      if (res.ok === 1) {
        print(`[init-cluster] Added shard '${shardId}'.`);
        added = true;
        break;
      }
      throw new Error(JSON.stringify(res));
    } catch (err) {
      if (String(err).includes("already exists") || err.code === 23) {
        added = true;
        break;
      }
      print(`[init-cluster] addShard(${shardId}) attempt ${attempt}/5 failed: ${err}`);
      if (attempt < 5) {
        sleep(2000);
      }
    }
  }
  if (!added) {
    throw new Error(`[init-cluster] Could not add shard '${shardId}'.`);
  }
}

const shardsAfter = adminDb.runCommand({ listShards: 1 }).shards || [];
const activeShards = shardsAfter.filter((s) => s.state === 1);
if (activeShards.length !== SHARDS.length) {
  throw new Error(`Expected ${SHARDS.length} active shards, found ${activeShards.length}: ${JSON.stringify(shardsAfter)}`);
}
print(`[init-cluster] All ${activeShards.length} shards are active: ${activeShards.map((s) => s._id).join(", ")}`);

// 2. Create/update application users on MONGO_DB
upsertUser(appDb, writerUser, writerPassword, [{ role: "readWrite", db: dbName }]);
upsertUser(appDb, readerUser, readerPassword, [{ role: "read", db: dbName }]);

// 3. Enable sharding on MONGO_DB (idempotent)
const dbMeta = configDb.databases.findOne({ _id: dbName });
if (!dbMeta || dbMeta.partitioned !== true) {
  try {
    const res = adminDb.runCommand({ enableSharding: dbName });
    if (res.ok !== 1 && res.code !== 23) {
      throw new Error(`enableSharding failed: ${JSON.stringify(res)}`);
    }
    print(`[init-cluster] Enabled sharding on database '${dbName}'.`);
  } catch (err) {
    if (err.code !== 23 && !String(err).includes("already enabled")) {
      throw err;
    }
    print(`[init-cluster] Sharding already enabled on '${dbName}'.`);
  }
} else {
  print(`[init-cluster] Sharding already enabled on '${dbName}' (primary=${dbMeta.primary}).`);
}

// 4. Define strict $jsonSchema validators
const stationsValidator = {
  $jsonSchema: {
    bsonType: "object",
    additionalProperties: false,
    required: [
      "_id",
      "station_code",
      "name",
      "city",
      "country",
      "region",
      "station_type",
      "elevation_m",
      "location",
      "sensors",
    ],
    properties: {
      _id: { bsonType: "string", minLength: 1 },
      station_code: { bsonType: "string", minLength: 1 },
      name: { bsonType: "string", minLength: 1 },
      city: { bsonType: "string", minLength: 1 },
      country: { bsonType: "string", enum: ["CZ", "SK", "PL", "DE", "AT"] },
      region: { bsonType: "string", minLength: 1 },
      station_type: { bsonType: "string", enum: ["urban", "suburban", "traffic", "background"] },
      elevation_m: { bsonType: ["int", "double"], minimum: -100, maximum: 5000 },
      location: {
        bsonType: "object",
        additionalProperties: false,
        required: ["type", "coordinates"],
        properties: {
          type: { bsonType: "string", enum: ["Point"] },
          coordinates: {
            bsonType: "array",
            minItems: 2,
            maxItems: 2,
            items: { bsonType: ["double", "int"] },
          },
        },
      },
      sensors: {
        bsonType: "array",
        minItems: 1,
        items: {
          bsonType: "object",
          additionalProperties: false,
          required: ["pollutant", "unit", "calibration_date"],
          properties: {
            pollutant: { bsonType: "string", enum: POLLUTANTS },
            unit: { bsonType: "string", minLength: 1 },
            calibration_date: { bsonType: "date" },
          },
        },
      },
    },
  },
};

const measurementsValidator = {
  $jsonSchema: {
    bsonType: "object",
    additionalProperties: false,
    required: [
      "station_code",
      "measured_at",
      "aqi_european",
      "aqi_category",
      "pollutants",
      "weather",
      "quality_flags",
    ],
    properties: {
      _id: { bsonType: "objectId" },
      station_code: { bsonType: "string", minLength: 1 },
      measured_at: { bsonType: "date" },
      aqi_european: { bsonType: ["int", "double"], minimum: 0, maximum: 500 },
      aqi_category: { bsonType: "string", enum: ["Good", "Fair", "Moderate", "Poor", "Very Poor"] },
      pollutants: {
        bsonType: "object",
        additionalProperties: false,
        required: POLLUTANTS,
        properties: {
          pm2_5: { bsonType: ["double", "int"], minimum: 0 },
          pm10: { bsonType: ["double", "int"], minimum: 0 },
          nitrogen_dioxide: { bsonType: ["double", "int"], minimum: 0 },
          ozone: { bsonType: ["double", "int"], minimum: 0 },
          sulphur_dioxide: { bsonType: ["double", "int"], minimum: 0 },
          carbon_monoxide: { bsonType: ["double", "int"], minimum: 0 },
        },
      },
      weather: {
        bsonType: "object",
        additionalProperties: false,
        required: ["temperature_c", "relative_humidity_pct", "wind_speed_kmh", "surface_pressure_hpa"],
        properties: {
          temperature_c: { bsonType: ["double", "int"], minimum: -60, maximum: 60 },
          relative_humidity_pct: { bsonType: ["int", "double"], minimum: 0, maximum: 100 },
          wind_speed_kmh: { bsonType: ["double", "int"], minimum: 0 },
          surface_pressure_hpa: { bsonType: ["double", "int"], minimum: 500, maximum: 1100 },
        },
      },
      quality_flags: {
        bsonType: "array",
        minItems: 1,
        items: { bsonType: "string", minLength: 1 },
      },
    },
  },
};

const alertsValidator = {
  $jsonSchema: {
    bsonType: "object",
    additionalProperties: false,
    required: [
      "alert_id",
      "station_code",
      "started_at",
      "ended_at",
      "duration_hours",
      "pollutant",
      "severity",
      "peak_value",
      "limit_value",
      "affected_groups",
      "recommended_actions",
    ],
    properties: {
      _id: { bsonType: "objectId" },
      alert_id: { bsonType: "string", minLength: 1 },
      station_code: { bsonType: "string", minLength: 1 },
      started_at: { bsonType: "date" },
      ended_at: { bsonType: "date" },
      duration_hours: { bsonType: ["int", "double"], minimum: 1 },
      pollutant: { bsonType: "string", enum: POLLUTANTS },
      severity: { bsonType: "string", enum: ["warning", "high", "critical"] },
      peak_value: { bsonType: ["double", "int"], minimum: 0 },
      limit_value: { bsonType: ["double", "int"], minimum: 0 },
      affected_groups: {
        bsonType: "array",
        minItems: 1,
        items: { bsonType: "string", minLength: 1 },
      },
      recommended_actions: {
        bsonType: "array",
        minItems: 1,
        items: { bsonType: "string", minLength: 1 },
      },
    },
  },
};

ensureCollection(appDb, "stations", stationsValidator);
ensureCollection(appDb, "measurements", measurementsValidator);
ensureCollection(appDb, "alerts", alertsValidator);

// 5. Shard measurements BEFORE importing data; configure 1 MB chunk size
const measNs = `${dbName}.measurements`;
appDb.measurements.createIndex({ station_code: "hashed" });
const collMeta = configDb.collections.findOne({ _id: measNs });
if (!collMeta) {
  const shardRes = adminDb.runCommand({
    shardCollection: measNs,
    key: { station_code: "hashed" },
    numInitialChunks: 6,
  });
  if (shardRes.ok !== 1) {
    throw new Error(`shardCollection(${measNs}) failed: ${JSON.stringify(shardRes)}`);
  }
  print(`[init-cluster] Sharded '${measNs}' on { station_code: "hashed" } with numInitialChunks=6.`);
} else {
  print(`[init-cluster] Collection '${measNs}' is already sharded.`);
}

const balCfgRes = adminDb.runCommand({
  configureCollectionBalancing: measNs,
  chunkSize: 1,
});
if (balCfgRes.ok !== 1) {
  throw new Error(`configureCollectionBalancing(${measNs}) failed: ${JSON.stringify(balCfgRes)}`);
}
print(`[init-cluster] Configured chunkSize=1 MB on '${measNs}'.`);

// 6. Create secondary indexes (idempotent)
appDb.stations.createIndex({ location: "2dsphere" });
appDb.stations.createIndex({ station_code: 1 }, { unique: true });
appDb.stations.createIndex({ country: 1, station_type: 1 });

appDb.measurements.createIndex({ station_code: 1, measured_at: -1 });
appDb.measurements.createIndex({ aqi_category: 1, measured_at: -1 });
appDb.measurements.createIndex({ quality_flags: 1 });
appDb.measurements.createIndex({ measured_at: -1 });

appDb.alerts.createIndex({ alert_id: 1 }, { unique: true });
appDb.alerts.createIndex({ station_code: 1, started_at: -1 });
appDb.alerts.createIndex({ pollutant: 1, severity: 1, started_at: -1 });
print("[init-cluster] Ensured all secondary indexes.");

// 7. Idempotent JSON import with ISO -> BSON Date conversion
function parseIsoDate(value) {
  if (typeof value !== "string") {
    throw new Error(`Expected ISO date string, got ${typeof value}: ${value}`);
  }
  const iso = /^\d{4}-\d{2}-\d{2}$/.test(value) ? `${value}T00:00:00Z` : value;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) {
    throw new Error(`Invalid date string: ${value}`);
  }
  return d;
}

function importIfEmpty(collName, filePath, expectedCount, transformFn) {
  const col = appDb.getCollection(collName);
  const current = col.countDocuments();
  if (current > 0) {
    print(`[init-cluster] Skipping import for '${collName}' (already contains ${current} docs).`);
  } else {
    print(`[init-cluster] Importing '${filePath}' into '${dbName}.${collName}'...`);
    const raw = fs.readFileSync(filePath, "utf8");
    const docs = JSON.parse(raw).map(transformFn);
    const batchSize = 1000;
    for (let i = 0; i < docs.length; i += batchSize) {
      const batch = docs.slice(i, i + batchSize);
      const res = col.insertMany(batch, { ordered: true });
      if (!res.acknowledged) {
        throw new Error(`insertMany failed for ${collName} at offset ${i}`);
      }
    }
    print(`[init-cluster] Imported ${docs.length} docs into '${collName}'.`);
  }

  const finalCount = col.countDocuments();
  if (finalCount !== expectedCount) {
    throw new Error(`Document count mismatch in '${collName}': expected ${expectedCount}, got ${finalCount}`);
  }
  print(`[init-cluster] Verified '${collName}': ${finalCount} docs.`);
}

importIfEmpty("stations", "/seed-data/stations.json", 45, (doc) => ({
  ...doc,
  sensors: doc.sensors.map((s) => ({
    ...s,
    calibration_date: parseIsoDate(s.calibration_date),
  })),
}));

importIfEmpty("measurements", "/seed-data/measurements.json", 15120, (doc) => ({
  ...doc,
  measured_at: parseIsoDate(doc.measured_at),
}));

importIfEmpty("alerts", "/seed-data/alerts.json", 512, (doc) => ({
  ...doc,
  started_at: parseIsoDate(doc.started_at),
  ended_at: parseIsoDate(doc.ended_at),
}));

// 8. Print distribution summary
const dist = adminDb
  .aggregate([
    { $shardedDataDistribution: {} },
    { $match: { ns: measNs } },
  ])
  .toArray();
print("[init-cluster] Sharded data distribution for measurements:");
print(JSON.stringify(dist, null, 2));
print("[init-cluster] Initialization complete.");
