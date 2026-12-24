// Shared k6 helpers for DevSync's load runs (spec §16.8; D460, D475).
//
// Sessions come from `scripts/seed_load.py sessions` (a 0600 file mounted read-only, deleted after
// the scenario). Each virtual user takes one account, keeps its cookies for the whole run
// (`noCookiesReset`, so the 15-minute token rotation works) and sends the CSRF token from its
// cookie jar on every write, with the Origin the API expects. Checks look at the content of each
// answer; any 5xx and any 429 the scenario didn't ask for are counted and fail the run.
import http from 'k6/http';
import { check } from 'k6';
import { Counter, Rate } from 'k6/metrics';

export const BASE = 'https://localhost:8443';
export const API = `${BASE}/api/v1`;
export const PROFILE = __ENV.PROFILE || 'smoke';
export const SESSIONS = JSON.parse(open(__ENV.SESSIONS));

export const serverErrors = new Counter('server_errors');
export const unexpected429 = new Counter('unexpected_429');
export const contentOk = new Rate('content_ok');
export const ops = {
  search: new Counter('op_search'),
  dashboard: new Counter('op_dashboard'),
  move: new Counter('op_task_move'),
  comment: new Counter('op_comment'),
  bid: new Counter('op_bid'),
  formation: new Counter('op_formation_run'),
};

// Nginx answers only to the host `localhost` (D450): resolve it to Nginx's fixed address.
export const baseOptions = {
  hosts: { localhost: '172.28.0.2' },
  insecureSkipTLSVerify: true, // in k6 only, never in the app (D460)
  noCookiesReset: true,
  discardResponseBodies: false,
  summaryTrendStats: ['avg', 'min', 'med', 'p(90)', 'p(95)', 'p(99)', 'max'],
};

const signedIn = {};

/** The account of this virtual user in `group`, signed in once (cookies set in its jar). */
export function account(group) {
  const list = SESSIONS[group];
  if (!list || list.length === 0) throw new Error(`no accounts for ${group}`);
  const acc = list[(__VU - 1) % list.length];
  if (!signedIn[acc.user_id]) {
    const jar = http.cookieJar();
    jar.set(BASE, '__Host-ds_session', acc.session, { secure: true, path: '/' });
    jar.set(BASE, '__Host-ds_csrf', acc.csrf, { secure: true, path: '/' });
    signedIn[acc.user_id] = true;
  }
  return acc;
}

function csrfToken() {
  const cookies = http.cookieJar().cookiesForURL(BASE);
  const values = cookies['__Host-ds_csrf'];
  return values && values.length ? values[0] : '';
}

function record(res, expected429) {
  if (res.status >= 500) serverErrors.add(1, { url: res.request.url.split('?')[0] });
  if (res.status === 429 && !expected429) unexpected429.add(1);
  return res;
}

const jsonHeaders = () => ({
  'Content-Type': 'application/json',
  'X-CSRF-Token': csrfToken(),
  Origin: BASE,
});

export function get(path, name, opts = {}) {
  return record(http.get(`${API}${path}`, { tags: { name }, ...opts.params }), opts.expect429);
}

export function post(path, body, name, opts = {}) {
  const params = { headers: { ...jsonHeaders(), ...(opts.headers || {}) }, tags: { name } };
  // Only when given: `responseCallback: undefined` drops the expected_response tag, and the
  // request would then be missing from every latency threshold.
  if (opts.callback) params.responseCallback = opts.callback;
  const res = http.post(`${API}${path}`, JSON.stringify(body), params);
  return record(res, opts.expect429);
}

const shown = {};

/** A content check that also feeds `content_ok` (DEBUG=1 prints the first failures). */
export function ok(res, label, fn) {
  let passed = false;
  try {
    passed = Boolean(fn(res));
  } catch (_e) {
    passed = false;
  }
  contentOk.add(passed);
  check(res, { [label]: () => passed });
  if (!passed && __ENV.DEBUG) {
    shown[label] = (shown[label] || 0) + 1;
    if (shown[label] <= 3) {
      console.warn(`${label}: ${res.status} ${res.request.method} ${res.request.url.replace(API, '')} ${String(res.body).slice(0, 300)}`);
    }
  }
  return passed;
}

export function body(res) {
  try {
    return res.json();
  } catch (_e) {
    return null;
  }
}

export function think(min = 1.5, max = 2.5) {
  return min + Math.random() * (max - min);
}

const WORDS = ['project', 'web', 'running', 'open', 'dashboard', 'report'];

/** Developers use the marketplace search; clients (403 there) browse the public list. */
export function search(acc) {
  const q = WORDS[Math.floor(Math.random() * WORDS.length)];
  const path = acc && acc.role === 'CLIENT' ? '/public/projects' : '/projects/search';
  const res = get(`${path}?q=${q}&limit=20`, 'search');
  ok(res, 'search lists projects', (r) => r.status === 200 && Array.isArray(body(r).items));
  ops.search.add(1);
}

export function dashboard(acc) {
  const res = get(`/projects/${acc.project_id}/dashboard`, 'dashboard');
  const want = acc.role === 'CLIENT' ? 'client' : 'member';
  ok(res, 'dashboard of the right project', (r) => r.status === 200 && body(r).view === want);
  ops.dashboard.add(1);
}

const taskState = {};

/** The developer moves one of their own tasks one column (TODO ↔ IN_PROGRESS) and checks it. */
export function moveTask(acc) {
  const id = acc.tasks[Math.floor(Math.random() * acc.tasks.length)];
  if (!taskState[id]) {
    const cur = get(`/tasks/${id}`, 'task');
    if (cur.status !== 200) return;
    taskState[id] = { status: body(cur).status, version: body(cur).version };
  }
  const state = taskState[id];
  const to = state.status === 'TODO' ? 'IN_PROGRESS' : 'TODO';
  const res = post(`/tasks/${id}/move`, { status: to }, 'task_move', {
    headers: { 'If-Match': String(state.version) },
  });
  const moved = ok(res, 'task moved to the asked column', (r) => r.status === 200 && body(r).status === to);
  if (moved) taskState[id] = { status: to, version: body(res).version };
  else delete taskState[id]; // read it again next time
  ops.move.add(1);
}

export function comment(acc) {
  const id = acc.tasks[Math.floor(Math.random() * acc.tasks.length)];
  const text = `Load comment ${__VU}-${__ITER}`;
  const res = post('/comments', { target_type: 'TASK', target_id: id, body: text }, 'comment');
  ok(res, 'comment saved', (r) => r.status === 201 && body(r).body === text);
  ops.comment.add(1);
}

const bidCursor = {};

/** A bid on the next open project this developer hasn't bid on (one standing bid each). */
export function bid(acc, step = 1) {
  const open = SESSIONS.open_projects;
  const start = ((__VU - 1) * 7) % open.length;
  const n = bidCursor[acc.user_id] || 0;
  if (n >= Math.min(15, open.length)) return false; // D475: ≤ 15 per developer per scenario
  bidCursor[acc.user_id] = n + 1;
  const project = open[(start + n * step) % open.length];
  const slot = project.slots[(__VU + n) % project.slots.length];
  const res = post(`/projects/${project.id}/bids`, {
    slot_id: slot, price_paisa: 2400000, days_needed: 20,
    proposal: 'Load bid', expected_contribution: 'My part, tested.',
  }, 'bid');
  ok(res, 'bid placed', (r) => r.status === 201 && typeof body(r).id === 'string');
  ops.bid.add(1);
  return true;
}
