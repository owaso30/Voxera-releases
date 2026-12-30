/** Authenticated /sync/* D1 handlers. */

import { MAX_HISTORY_ENTRIES } from './constants.js';
import { json } from './http.js';


// ------------------------------
// user_settings 同期
// ------------------------------

export async function getUserSettings(userId, env) {
  try {
    const row = await env.DB.prepare(
      'SELECT data, version, updated_at FROM user_settings WHERE user_id = ?'
    )
      .bind(userId)
      .first();

    if (!row) {
      return json(200, {
        version: 0,
        data: null,
      });
    }

    let data;
    try {
      data = JSON.parse(row.data);
    } catch {
      data = null;
    }

    return json(200, {
      version: row.version,
      updated_at: row.updated_at,
      data,
    });
  } catch {
    return json(500, { error: 'Failed to load settings' });
  }
}


export async function updateUserSettings(userId, request, env) {
  let body;
  try {
    body = await request.json();
  } catch {
    return json(400, { error: 'Invalid JSON body' });
  }

  const clientVersion = typeof body.version === 'number' ? body.version : 0;
  const data = body.data;

  if (data === undefined) {
    return json(400, { error: 'data is required' });
  }

  const serialized = JSON.stringify(data);
  const now = new Date().toISOString();

  try {
    const existing = await env.DB.prepare(
      'SELECT version FROM user_settings WHERE user_id = ?'
    )
      .bind(userId)
      .first();

    if (existing && typeof existing.version === 'number' && clientVersion < existing.version) {
      return json(409, {
        error: 'Version conflict',
        current_version: existing.version,
      });
    }

    const nextVersion = (existing && existing.version + 1) || 1;

    await env.DB.prepare(
      `INSERT INTO user_settings (user_id, data, version, updated_at)
       VALUES (?, ?, ?, ?)
       ON CONFLICT(user_id) DO UPDATE SET
         data = excluded.data,
         version = excluded.version,
         updated_at = excluded.updated_at`
    )
      .bind(userId, serialized, nextVersion, now)
      .run();

    return json(200, {
      version: nextVersion,
      updated_at: now,
    });
  } catch {
    return json(500, { error: 'Failed to update settings' });
  }
}


// ------------------------------
// user_dictionary 同期
// ------------------------------

export async function getUserDictionary(userId, env) {
  try {
    const row = await env.DB.prepare(
      'SELECT data, version, updated_at FROM user_dictionary WHERE user_id = ?'
    )
      .bind(userId)
      .first();

    if (!row) {
      return json(200, { version: 0, data: null });
    }

    let data;
    try {
      data = JSON.parse(row.data);
    } catch {
      data = null;
    }

    return json(200, {
      version: row.version,
      updated_at: row.updated_at,
      data,
    });
  } catch {
    return json(500, { error: 'Failed to load dictionary' });
  }
}


export async function updateUserDictionary(userId, request, env) {
  let body;
  try {
    body = await request.json();
  } catch {
    return json(400, { error: 'Invalid JSON body' });
  }

  const clientVersion = typeof body.version === 'number' ? body.version : 0;
  const data = body.data;

  if (data === undefined || data === null || typeof data !== 'object' || Array.isArray(data)) {
    return json(400, { error: 'data must be a JSON object' });
  }
  if (data.recognition_words != null && !Array.isArray(data.recognition_words)) {
    return json(400, { error: 'recognition_words must be an array' });
  }

  const payload = {
    recognition_words: Array.isArray(data.recognition_words) ? data.recognition_words : [],
  };
  const serialized = JSON.stringify(payload);
  const now = new Date().toISOString();

  try {
    const existing = await env.DB.prepare(
      'SELECT version FROM user_dictionary WHERE user_id = ?'
    )
      .bind(userId)
      .first();

    if (existing && typeof existing.version === 'number' && clientVersion < existing.version) {
      return json(409, {
        error: 'Version conflict',
        current_version: existing.version,
      });
    }

    const nextVersion = (existing && existing.version + 1) || 1;

    await env.DB.prepare(
      `INSERT INTO user_dictionary (user_id, data, version, updated_at)
       VALUES (?, ?, ?, ?)
       ON CONFLICT(user_id) DO UPDATE SET
         data = excluded.data,
         version = excluded.version,
         updated_at = excluded.updated_at`
    )
      .bind(userId, serialized, nextVersion, now)
      .run();

    return json(200, { version: nextVersion, updated_at: now });
  } catch {
    return json(500, { error: 'Failed to update dictionary' });
  }
}


// ------------------------------
// user_history 同期
// ------------------------------

export async function getUserHistory(userId, env) {
  try {
    const row = await env.DB.prepare(
      'SELECT data, version, updated_at FROM user_history WHERE user_id = ?'
    )
      .bind(userId)
      .first();

    if (!row) {
      return json(200, { version: 0, data: null });
    }

    let data;
    try {
      data = JSON.parse(row.data);
    } catch {
      data = null;
    }

    return json(200, {
      version: row.version,
      updated_at: row.updated_at,
      data,
    });
  } catch {
    return json(500, { error: 'Failed to load history' });
  }
}


export async function updateUserHistory(userId, request, env) {
  let body;
  try {
    body = await request.json();
  } catch {
    return json(400, { error: 'Invalid JSON body' });
  }

  const clientVersion = typeof body.version === 'number' ? body.version : 0;
  let data = body.data;

  if (!Array.isArray(data)) {
    return json(400, { error: 'data must be a JSON array' });
  }

  if (data.length > MAX_HISTORY_ENTRIES) {
    data = data.slice(-MAX_HISTORY_ENTRIES);
  }

  const serialized = JSON.stringify(data);
  if (serialized.length > 900000) {
    return json(413, { error: 'History payload too large' });
  }

  const now = new Date().toISOString();

  try {
    const existing = await env.DB.prepare(
      'SELECT version FROM user_history WHERE user_id = ?'
    )
      .bind(userId)
      .first();

    if (existing && typeof existing.version === 'number' && clientVersion < existing.version) {
      return json(409, {
        error: 'Version conflict',
        current_version: existing.version,
      });
    }

    const nextVersion = (existing && existing.version + 1) || 1;

    await env.DB.prepare(
      `INSERT INTO user_history (user_id, data, version, updated_at)
       VALUES (?, ?, ?, ?)
       ON CONFLICT(user_id) DO UPDATE SET
         data = excluded.data,
         version = excluded.version,
         updated_at = excluded.updated_at`
    )
      .bind(userId, serialized, nextVersion, now)
      .run();

    return json(200, { version: nextVersion, updated_at: now });
  } catch {
    return json(500, { error: 'Failed to update history' });
  }
}


// ------------------------------
// user_custom_instructions 同期
// ------------------------------

export async function getUserCustomInstructions(userId, env) {
  try {
    const row = await env.DB.prepare(
      'SELECT data, version, updated_at FROM user_custom_instructions WHERE user_id = ?'
    )
      .bind(userId)
      .first();

    if (!row) {
      return json(200, { version: 0, data: null });
    }

    let data;
    try {
      data = JSON.parse(row.data);
    } catch {
      data = null;
    }

    return json(200, {
      version: row.version,
      updated_at: row.updated_at,
      data,
    });
  } catch {
    return json(500, { error: 'Failed to load custom instructions' });
  }
}


export async function updateUserCustomInstructions(userId, request, env) {
  let body;
  try {
    body = await request.json();
  } catch {
    return json(400, { error: 'Invalid JSON body' });
  }

  const clientVersion = typeof body.version === 'number' ? body.version : 0;
  const data = body.data;

  if (data === undefined || data === null || typeof data !== 'object' || Array.isArray(data)) {
    return json(400, { error: 'data must be a JSON object' });
  }

  const serialized = JSON.stringify(data);
  if (serialized.length > 500000) {
    return json(413, { error: 'Custom instructions payload too large' });
  }

  const now = new Date().toISOString();

  try {
    const existing = await env.DB.prepare(
      'SELECT version FROM user_custom_instructions WHERE user_id = ?'
    )
      .bind(userId)
      .first();

    if (existing && typeof existing.version === 'number' && clientVersion < existing.version) {
      return json(409, {
        error: 'Version conflict',
        current_version: existing.version,
      });
    }

    const nextVersion = (existing && existing.version + 1) || 1;

    await env.DB.prepare(
      `INSERT INTO user_custom_instructions (user_id, data, version, updated_at)
       VALUES (?, ?, ?, ?)
       ON CONFLICT(user_id) DO UPDATE SET
         data = excluded.data,
         version = excluded.version,
         updated_at = excluded.updated_at`
    )
      .bind(userId, serialized, nextVersion, now)
      .run();

    return json(200, { version: nextVersion, updated_at: now });
  } catch {
    return json(500, { error: 'Failed to update custom instructions' });
  }
}


// ------------------------------
// user_usage（Free ワードクォータ等・JSON blob）
// ------------------------------

export async function getUserUsage(userId, env) {
  try {
    const row = await env.DB.prepare(
      'SELECT data, version, updated_at FROM user_usage WHERE user_id = ?'
    )
      .bind(userId)
      .first();

    if (!row) {
      return json(200, { version: 0, data: null });
    }

    let data;
    try {
      data = JSON.parse(row.data);
    } catch {
      data = null;
    }

    return json(200, {
      version: row.version,
      updated_at: row.updated_at,
      data,
    });
  } catch {
    return json(500, { error: 'Failed to load usage' });
  }
}


export async function updateUserUsage(userId, request, env) {
  let body;
  try {
    body = await request.json();
  } catch {
    return json(400, { error: 'Invalid JSON body' });
  }

  const clientVersion = typeof body.version === 'number' ? body.version : 0;
  const data = body.data;

  if (data === undefined || data === null || typeof data !== 'object' || Array.isArray(data)) {
    return json(400, { error: 'data must be a JSON object' });
  }

  const serialized = JSON.stringify(data);
  if (serialized.length > 32000) {
    return json(413, { error: 'Usage payload too large' });
  }

  const now = new Date().toISOString();

  try {
    const existing = await env.DB.prepare(
      'SELECT version FROM user_usage WHERE user_id = ?'
    )
      .bind(userId)
      .first();

    if (existing && typeof existing.version === 'number' && clientVersion < existing.version) {
      return json(409, {
        error: 'Version conflict',
        current_version: existing.version,
      });
    }

    const nextVersion = (existing && existing.version + 1) || 1;

    await env.DB.prepare(
      `INSERT INTO user_usage (user_id, data, version, updated_at)
       VALUES (?, ?, ?, ?)
       ON CONFLICT(user_id) DO UPDATE SET
         data = excluded.data,
         version = excluded.version,
         updated_at = excluded.updated_at`
    )
      .bind(userId, serialized, nextVersion, now)
      .run();

    return json(200, { version: nextVersion, updated_at: now });
  } catch {
    return json(500, { error: 'Failed to update usage' });
  }
}
