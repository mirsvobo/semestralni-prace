"use strict";

const dbName = process.env.MONGO_DB;
const adminUser = process.env.MONGO_ADMIN_USER;
const adminPassword = process.env.MONGO_ADMIN_PASSWORD;

if (!dbName || !adminUser || !adminPassword) {
  throw new Error("Missing required env vars: MONGO_DB, MONGO_ADMIN_USER, MONGO_ADMIN_PASSWORD");
}

const encUser = encodeURIComponent(adminUser);
const encPass = encodeURIComponent(adminPassword);
const mongosUri = `mongodb://${encUser}:${encPass}@127.0.0.1:27017/admin?authSource=admin&serverSelectionTimeoutMS=15000`;

const REPLICA_SETS = [
  { name: "cfgRS", hosts: "cfg-1:27017,cfg-2:27017,cfg-3:27017" },
  { name: "shard1rs", hosts: "shard1-a:27017,shard1-b:27017,shard1-c:27017" },
  { name: "shard2rs", hosts: "shard2-a:27017,shard2-b:27017,shard2-c:27017" },
  { name: "shard3rs", hosts: "shard3-a:27017,shard3-b:27017,shard3-c:27017" },
];

const EXPECTED_COUNTS = {
  stations: 45,
  measurements: 15120,
  alerts: 512,
};

let failed = false;
function fail(msg) {
  print(`ERROR: ${msg}`);
  failed = true;
}

const conn = new Mongo(mongosUri);
const adminDb = conn.getDB("admin");
const configDb = conn.getDB("config");
const appDb = conn.getDB(dbName);

print("==========================================================");
print("1) SHARDED CLUSTER STATUS (via mongos)");
print("==========================================================");
const shardsRes = adminDb.runCommand({ listShards: 1 });
const shards = shardsRes.shards || [];
for (const s of shards) {
  print(`  Shard: ${s._id} | state=${s.state} | host=${s.host}`);
}
if (shards.filter((s) => s.state === 1).length !== 3) {
  fail(`Expected 3 active shards, got ${shards.filter((s) => s.state === 1).length}`);
}

const balStatus = adminDb.runCommand({ balancerStatus: 1 });
print(`  Balancer: mode=${balStatus.mode}, inBalancerRound=${balStatus.inBalancerRound}`);

const measNs = `${dbName}.measurements`;
const collMeta = configDb.collections.findOne({ _id: measNs });
if (collMeta) {
  const chunkMb = collMeta.maxChunkSizeBytes
    ? `${collMeta.maxChunkSizeBytes / (1024 * 1024)} MB (${collMeta.maxChunkSizeBytes} B)`
    : `${collMeta.chunkSize ?? "default"} MB`;
  print(
    `  Collection '${measNs}': key=${JSON.stringify(collMeta.key)}, chunkSize=${chunkMb}`
  );
} else {
  fail(`Collection '${measNs}' is not registered as sharded in config.collections`);
}

print("\n--- sh.status() ---");
db = conn.getDB("admin");
printjson(sh.status());

print("\n==========================================================");
print("2) REPLICA SET HEALTH & REPLICATION LAG");
print("==========================================================");
for (const rsInfo of REPLICA_SETS) {
  const rsUri = `mongodb://${encUser}:${encPass}@${rsInfo.hosts}/admin?replicaSet=${rsInfo.name}&authSource=admin&serverSelectionTimeoutMS=15000`;
  print(`\n[${rsInfo.name}]`);
  try {
    const rsConn = new Mongo(rsUri);
    const st = rsConn.getDB("admin").runCommand({ replSetGetStatus: 1 });
    const members = st.members || [];
    const primary = members.find((m) => m.stateStr === "PRIMARY" && m.health === 1);
    const healthySecondaries = members.filter((m) => m.stateStr === "SECONDARY" && m.health === 1);
    const primaryOptimeMs = primary && primary.optimeDate ? primary.optimeDate.getTime() : null;

    for (const m of members) {
      const lagStr =
        primaryOptimeMs !== null && m.optimeDate
          ? `${((primaryOptimeMs - m.optimeDate.getTime()) / 1000).toFixed(3)} s`
          : "N/A";
      print(`  ${m.name.padEnd(18)} state=${m.stateStr.padEnd(10)} health=${m.health} lag=${lagStr}`);
    }

    if (!primary || healthySecondaries.length !== 2) {
      fail(`Replica set ${rsInfo.name} unhealthy: primary=${!!primary}, healthySecondaries=${healthySecondaries.length}`);
    }
  } catch (err) {
    fail(`Cannot query replica set ${rsInfo.name}: ${err}`);
  }
}

print("\n==========================================================");
print(`3) DOCUMENT COUNTS (database: ${dbName})`);
print("==========================================================");
for (const [collName, expected] of Object.entries(EXPECTED_COUNTS)) {
  const count = appDb.getCollection(collName).countDocuments();
  const okStr = count === expected ? "OK" : `MISMATCH (expected ${expected})`;
  print(`  ${collName.padEnd(15)} ${String(count).padStart(7)}  [${okStr}]`);
  if (count !== expected) {
    fail(`Collection ${collName} count ${count} !== expected ${expected}`);
  }
}

print("\n==========================================================");
print(`4) SHARDED DATA DISTRIBUTION (${measNs})`);
print("==========================================================");
const dist = adminDb
  .aggregate([
    { $shardedDataDistribution: {} },
    { $match: { ns: measNs } },
  ])
  .toArray();

if (dist.length === 0) {
  fail(`No $shardedDataDistribution entry found for ${measNs}`);
} else {
  const shardEntries = dist[0].shards || [];
  let sumDocs = 0;
  let shardsWithData = 0;
  for (const shEntry of shardEntries) {
    const count = Number(shEntry.numOwnedDocuments ?? 0);
    const sizeBytes = Number(shEntry.ownedSizeBytes ?? 0);
    sumDocs += count;
    if (count > 0) {
      shardsWithData += 1;
    }
    print(
      `  ${shEntry.shardName.padEnd(10)} docs=${String(count).padStart(6)}  size=${(sizeBytes / 1024).toFixed(1).padStart(8)} KB  orphans=${shEntry.numOrphanedDocs ?? 0}`
    );
  }
  print(`  TOTAL      docs=${String(sumDocs).padStart(6)}  across ${shardsWithData}/${shards.length} shards`);
  if (shardsWithData < 3) {
    fail(`Expected measurements on all 3 shards, found data on ${shardsWithData} shard(s)`);
  }
  if (sumDocs !== EXPECTED_COUNTS.measurements) {
    fail(`Sum of shard docs (${sumDocs}) !== expected (${EXPECTED_COUNTS.measurements})`);
  }
}

print("\n--- measurements.getShardDistribution() ---");
printjson(appDb.measurements.getShardDistribution());

print("\n==========================================================");
if (failed) {
  print("CHECK RESULT: FAILED");
  quit(1);
}
print("CHECK RESULT: PASSED");
quit(0);
