"use strict";

const rsName = process.env.RS_NAME;
const isConfigSvr = (process.env.IS_CONFIGSVR || "false").toLowerCase() === "true";
const membersRaw = process.env.RS_MEMBERS;
const adminUser = process.env.MONGO_ADMIN_USER;
const adminPassword = process.env.MONGO_ADMIN_PASSWORD;

if (!rsName || !membersRaw || !adminUser || !adminPassword) {
  throw new Error("Missing required env vars: RS_NAME, RS_MEMBERS, MONGO_ADMIN_USER, MONGO_ADMIN_PASSWORD");
}

const memberList = membersRaw.split(",").map((s) => s.trim()).filter(Boolean);
if (memberList.length < 1) {
  throw new Error(`Invalid RS_MEMBERS for ${rsName}: ${membersRaw}`);
}

const encUser = encodeURIComponent(adminUser);
const encPass = encodeURIComponent(adminPassword);
const localUri = "mongodb://127.0.0.1:27017/?directConnection=true&serverSelectionTimeoutMS=5000";
const authUri = `mongodb://${encUser}:${encPass}@${memberList.join(",")}/admin?replicaSet=${rsName}&authSource=admin&serverSelectionTimeoutMS=15000`;

function wait(ms) {
  sleep(ms);
}

function getLocalConn() {
  return new Mongo(localUri);
}

function tryAuthConn() {
  try {
    const conn = new Mongo(authUri);
    const admin = conn.getDB("admin");
    const pingRes = admin.runCommand({ ping: 1 });
    if (pingRes.ok !== 1) {
      return null;
    }
    const statusRes = admin.runCommand({ replSetGetStatus: 1 });
    if (statusRes.ok !== 1) {
      return null;
    }
    return conn;
  } catch (err) {
    return null;
  }
}

print(`[init-rs:${rsName}] Checking local node (127.0.0.1:27017)...`);
const localConn = getLocalConn();
const localAdmin = localConn.getDB("admin");

let helloRes = localAdmin.runCommand({ hello: 1 });
if (helloRes.setName !== rsName) {
  const rsConfig = {
    _id: rsName,
    members: memberList.map((host, idx) => ({
      _id: idx,
      host,
      priority: idx === 0 ? 2 : 1,
    })),
  };
  if (isConfigSvr) {
    rsConfig.configsvr = true;
  }
  print(`[init-rs:${rsName}] Initiating replica set with members: ${memberList.join(", ")}`);
  try {
    const initRes = localAdmin.runCommand({ replSetInitiate: rsConfig });
    if (initRes.ok !== 1 && initRes.code !== 23) {
      throw new Error(`replSetInitiate failed: ${JSON.stringify(initRes)}`);
    }
  } catch (err) {
    if (err.code !== 23 && !String(err).includes("already initialized")) {
      throw err;
    }
    print(`[init-rs:${rsName}] Replica set already initialized.`);
  }
} else {
  print(`[init-rs:${rsName}] Replica set already initiated (setName=${helloRes.setName}).`);
}

print(`[init-rs:${rsName}] Waiting for PRIMARY election...`);
let hasPrimary = false;
for (let i = 0; i < 90; i++) {
  try {
    helloRes = localAdmin.runCommand({ hello: 1 });
    if (helloRes.primary) {
      hasPrimary = true;
      print(`[init-rs:${rsName}] PRIMARY elected: ${helloRes.primary}`);
      break;
    }
  } catch (err) {
    // Retry until election settles
  }
  wait(1000);
}
if (!hasPrimary) {
  throw new Error(`[init-rs:${rsName}] Timed out waiting for PRIMARY election`);
}

let authConn = tryAuthConn();
if (authConn) {
  print(`[init-rs:${rsName}] Admin user already exists and authenticated successfully.`);
} else {
  print(`[init-rs:${rsName}] Admin user not yet usable; waiting for local node to become writable PRIMARY...`);
  let isLocalPrimary = false;
  for (let i = 0; i < 60; i++) {
    try {
      helloRes = localAdmin.runCommand({ hello: 1 });
      if (helloRes.isWritablePrimary === true) {
        isLocalPrimary = true;
        break;
      }
    } catch (err) {
      // Retry
    }
    wait(1000);
  }
  if (!isLocalPrimary) {
    throw new Error(`[init-rs:${rsName}] Local node did not become writable PRIMARY within 60s`);
  }

  print(`[init-rs:${rsName}] Creating admin user via localhost exception...`);
  try {
    localAdmin.createUser({
      user: adminUser,
      pwd: adminPassword,
      roles: [{ role: "root", db: "admin" }],
    });
    print(`[init-rs:${rsName}] Created admin user '${adminUser}'.`);
  } catch (err) {
    const msg = String(err);
    if (err.code === 51003 || err.code === 11000 || msg.includes("already exists")) {
      print(`[init-rs:${rsName}] Admin user '${adminUser}' already exists.`);
    } else {
      throw err;
    }
  }

  for (let i = 0; i < 15; i++) {
    authConn = tryAuthConn();
    if (authConn) {
      break;
    }
    wait(1000);
  }
  if (!authConn) {
    throw new Error(`[init-rs:${rsName}] Failed to authenticate as '${adminUser}' after creation`);
  }
}

print(`[init-rs:${rsName}] Waiting for all ${memberList.length} members to be healthy PRIMARY/SECONDARY...`);
let finalStatus = null;
let allHealthy = false;
for (let i = 0; i < 60; i++) {
  try {
    const st = authConn.getDB("admin").runCommand({ replSetGetStatus: 1 });
    if (st.ok === 1 && Array.isArray(st.members) && st.members.length === memberList.length) {
      const primaries = st.members.filter((m) => m.stateStr === "PRIMARY" && m.health === 1).length;
      const validMembers = st.members.filter(
        (m) => m.health === 1 && (m.stateStr === "PRIMARY" || m.stateStr === "SECONDARY")
      ).length;
      finalStatus = st;
      if (primaries === 1 && validMembers === memberList.length) {
        allHealthy = true;
        break;
      }
    }
  } catch (err) {
    // Re-poll on transient failover or network blip
  }
  wait(1000);
}

if (!allHealthy) {
  throw new Error(
    `[init-rs:${rsName}] Members did not reach healthy state in time: ${JSON.stringify(
      finalStatus ? finalStatus.members.map((m) => ({ name: m.name, stateStr: m.stateStr, health: m.health })) : null
    )}`
  );
}

const summary = finalStatus.members.map((m) => `${m.name}=${m.stateStr}(h:${m.health})`).join(", ");
print(`[init-rs:${rsName}] READY: ${summary}`);
