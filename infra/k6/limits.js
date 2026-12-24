// Limits (spec §14.8, §16.8; D460): one client goes over its 120 requests/min while 20 normal
// users carry on. The client sends 4 requests/s from its one source address (under Nginx's 20 r/s
// per address, so every 429 it gets is the app's per-user limit): after ~120 in a minute it must
// get 429 RATE_LIMITED with a positive `Retry-After`, and the others must see no 429 and keep the
// mixed latency thresholds. smoke: 1 min with the seeded smoke accounts; full: 2 min.
import http from 'k6/http';
import { sleep } from 'k6';
import { Counter, Rate } from 'k6/metrics';
import {
  PROFILE, account, baseOptions, body, get, ok, search, think,
} from './lib.js';

const full = PROFILE === 'full';
const DURATION = full ? '2m' : '1m';
const limited = new Counter('limited_429');
const limitedWellFormed = new Rate('limited_well_formed');

export const options = {
  ...baseOptions,
  scenarios: {
    over: {
      executor: 'constant-arrival-rate',
      rate: 4,
      timeUnit: '1s',
      duration: DURATION,
      preAllocatedVUs: 1,
      maxVUs: 1, // one client, one address
      exec: 'over',
    },
    normal: {
      executor: 'constant-vus',
      vus: __ENV.LIMITS_USERS ? Number(__ENV.LIMITS_USERS) : full ? 20 : 4,
      duration: DURATION,
      exec: 'normal',
    },
  },
  thresholds: {
    'http_req_duration{scenario:normal,expected_response:true}': ['p(95)<400', 'p(99)<1000'],
    'http_req_failed{scenario:normal}': ['rate<0.005'],
    server_errors: ['count==0'],
    unexpected_429: ['count==0'],
    'content_ok{scenario:normal}': ['rate>0.99'],
    limited_429: ['count>0'],
    limited_well_formed: ['rate==1'],
  },
};

const allow429 = http.expectedStatuses(200, 429);

export function over() {
  account('limits_client');
  const res = get('/notifications?limit=20', 'over_limit', {
    expect429: true,
    params: { responseCallback: allow429 },
  });
  if (res.status === 429) {
    limited.add(1);
    const wait = Number(res.headers['Retry-After']);
    const b = body(res);
    limitedWellFormed.add(
      Number.isInteger(wait) && wait > 0 && b && b.error && b.error.code === 'RATE_LIMITED',
    );
  } else {
    ok(res, 'client under its limit answered', (r) => r.status === 200 && Array.isArray(body(r).items));
  }
}

export function normal() {
  const acc = account('limits');
  if (Math.random() < 0.7) search(acc);
  else {
    const res = get('/notifications?limit=20', 'notifications');
    ok(res, 'notifications listed', (r) => r.status === 200 && Array.isArray(body(r).items));
  }
  sleep(think());
}
