// Spike (spec §16.8; D460): 0 → 400 users in 30 s, held 60 s, then back to a normal 50 users.
// "No crash; back to normal within 60 s": requests sent 60 s or more after the peak ended (the
// `after` window) must meet the mixed thresholds, with no 5xx. During the spike itself 5xx are
// counted and reported, and the run records container restarts and OOM kills (load_run.py).
// Accounts: 320 developers and 80 clients with no project (seed_load `spike`), so the spike is
// reads only: marketplace search, recommendations and notifications; clients the public list and
// notifications (D489). One account and one source address per user, 1 s think → ≤ 60 req/min.
// smoke: the same shape with the seeded smoke accounts and a 20-user peak.
import exec from 'k6/execution';
import { sleep } from 'k6';
import { PROFILE, SESSIONS, account, baseOptions, body, get, ok, search } from './lib.js';

const full = PROFILE === 'full';
const PEAK = full ? 400 : SESSIONS.spike.length;
const NORMAL = full ? 50 : Math.max(2, Math.floor(PEAK / 8));
// Stage ends, seconds from the start: ramp 30, hold to 90, drop to 100, normal until 190.
const PEAK_ENDS = 90;
const AFTER = PEAK_ENDS + 10 + 60; // drop done + 60 s to recover

export const options = {
  ...baseOptions,
  scenarios: {
    spike: {
      executor: 'ramping-vus',
      startVUs: 0,
      stages: [
        { duration: '30s', target: PEAK },
        { duration: '60s', target: PEAK },
        { duration: '10s', target: NORMAL },
        { duration: '90s', target: NORMAL },
      ],
      gracefulRampDown: '10s',
      exec: 'spike',
    },
  },
  thresholds: {
    'http_req_duration{window:after,expected_response:true}': ['p(95)<400', 'p(99)<1000'],
    'http_req_failed{window:after}': ['rate<0.005'],
    'server_errors{window:after}': ['count==0'],
    unexpected_429: ['count==0'],
    'content_ok{window:after}': ['rate>0.99'],
  },
};

function window() {
  const s = exec.instance.currentTestRunDuration / 1000;
  if (s < 30) return 'ramp';
  if (s < PEAK_ENDS) return 'peak';
  if (s < AFTER) return 'drop';
  return 'after';
}

export function spike() {
  exec.vu.metrics.tags.window = window();
  const acc = account('spike');
  const r = Math.random() * 100;
  if (acc.role === 'CLIENT' || r < 60) search(acc);
  else if (r < 80) {
    const res = get('/projects/recommended', 'recommended');
    ok(res, 'recommendations listed', (x) => x.status === 200 && Array.isArray(body(x)));
  } else {
    const res = get('/notifications?limit=20', 'notifications');
    ok(res, 'notifications listed', (x) => x.status === 200 && Array.isArray(body(x).items));
  }
  sleep(1);
}
