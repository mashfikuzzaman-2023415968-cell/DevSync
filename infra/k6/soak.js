// Soak (spec §16.8; D460, plan §9): 100 users for 30 min plus a pool of 300 bidders.
// Users: the soak teams (80 developers, 20 clients), think 2.5–3.5 s ≤ 20 req/min each. Developers
// search 60 %, dashboard 17 %, move a task 15 %, comment 8 % (≤ 20 × 0.08 × 30 = 48 comments in
// the run, under 60/h); clients search 60 %, dashboard 40 %. Bidders: 300 developers, 10 bids
// each, one every 180 s, each on a different open project → ≈ 3,000 bids ≈ 5 % of the traffic;
// 10 per bidder ≤ 20/h and ≤ 30 open bids. Accounts follow the VU number within each group, so
// two VUs sharing an account would show up as 429s (a failed run), never as a quiet pass.
// k6 holds the latency and error thresholds; memory growth (< 100 MB per API replica) and pool
// timeouts (0) are measured outside k6 by load_run.py from `docker stats` and the metrics.
// smoke: 2 min, the seeded smoke accounts, 2 bids per bidder 40 s apart.
import { sleep } from 'k6';
import {
  PROFILE, account, baseOptions, bid, comment, dashboard, moveTask, search, think,
} from './lib.js';

const full = PROFILE === 'full';
const DURATION = full ? '30m' : '2m';
const BIDS_EACH = full ? 10 : 2;
const BID_GAP = full ? 180 : 40;

export const options = {
  ...baseOptions,
  scenarios: {
    users: {
      executor: 'constant-vus',
      vus: __ENV.SOAK_USERS ? Number(__ENV.SOAK_USERS) : full ? 100 : 10,
      duration: DURATION,
      exec: 'users',
    },
    bidders: {
      executor: 'per-vu-iterations',
      vus: __ENV.SOAK_BIDDERS ? Number(__ENV.SOAK_BIDDERS) : full ? 300 : 10,
      iterations: BIDS_EACH,
      maxDuration: DURATION,
      exec: 'bidders',
    },
  },
  thresholds: {
    'http_req_duration{expected_response:true}': ['p(95)<400', 'p(99)<1000'],
    http_req_failed: ['rate<0.005'],
    server_errors: ['count==0'],
    unexpected_429: ['count==0'],
    content_ok: ['rate>0.99'],
  },
};

export function users() {
  const acc = account('soak');
  const r = Math.random() * 100;
  if (acc.role === 'CLIENT') {
    if (r < 60) search(acc);
    else dashboard(acc);
  } else if (r < 60) search(acc);
  else if (r < 77) dashboard(acc);
  else if (r < 92) moveTask(acc);
  else comment(acc);
  sleep(think(2.5, 3.5));
}

export function bidders() {
  // Spread the first bids over the first gap, so 300 bidders don't all bid in one second.
  if (__ITER === 0) sleep(Math.random() * BID_GAP);
  const acc = account('soak_bidders');
  bid(acc, 7); // step 7 over the open projects: neighbours bid on different projects
  sleep(BID_GAP);
}
