// Mixed load with formation runs during it (spec §16.8; D460, plan §9).
// full: 200 users for 10 min (160 developers + 40 clients, one account each), think 1.5–2.5 s;
// developers 60 % search, 15 % dashboard, 19 % task move or comment, 6 % bid; clients 60 %
// search, 40 % dashboard → 60 / 20 / 15 / 5 overall. 10 clients start 3 formation runs each,
// one every 20 s, and follow each to its end. smoke: the same with the seeded smoke accounts, 1 min.
import http from 'k6/http';
import { sleep } from 'k6';
import { Trend } from 'k6/metrics';
import {
  BASE, PROFILE, SESSIONS, account, baseOptions, bid, body, comment, dashboard, get, moveTask,
  ok, ops, post, search, think,
} from './lib.js';

const full = PROFILE === 'full';
const USERS = SESSIONS.mixed.length;
const FORMERS = SESSIONS.formation.length;
const formationE2E = new Trend('formation_e2e', true);

export const options = {
  ...baseOptions,
  scenarios: {
    users: {
      executor: 'constant-vus',
      vus: USERS,
      duration: full ? '10m' : '1m',
      exec: 'users',
    },
    formation: {
      executor: 'per-vu-iterations',
      vus: 1, // runs one after another, 20 s apart, like a few busy clients
      iterations: FORMERS,
      maxDuration: full ? '12m' : '3m',
      startTime: '30s',
      exec: 'formation',
    },
  },
  thresholds: {
    'http_req_duration{scenario:users,expected_response:true}': ['p(95)<400', 'p(99)<1000'],
    'http_req_failed{scenario:users}': ['rate<0.005'],
    server_errors: ['count==0'],
    unexpected_429: ['count==0'],
    content_ok: ['rate>0.99'],
    formation_e2e: ['p(95)<8000'],
  },
};

export function users() {
  const acc = account('mixed');
  const r = Math.random() * 100;
  if (acc.role === 'CLIENT') {
    if (r < 60) search(acc);
    else dashboard(acc);
  } else if (r < 60) search(acc);
  else if (r < 75) dashboard(acc);
  else if (r < 84.5) moveTask(acc);
  else if (r < 94) comment(acc);
  else if (!bid(acc)) search(acc); // out of open projects for this developer: a read instead
  sleep(think());
}

const FINAL = ['SUCCEEDED', 'INFEASIBLE', 'FAILED'];

export function formation() {
  // Iteration i is the i-th ready project; the 10 clients' 3 projects each are interleaved.
  const acc = SESSIONS.formation[__ITER % FORMERS];
  const jar = http.cookieJar(); // this VU acts as each project's owner in turn
  jar.set(BASE, '__Host-ds_session', acc.session, { secure: true, path: '/' });
  jar.set(BASE, '__Host-ds_csrf', acc.csrf, { secure: true, path: '/' });
  const started = Date.now();
  const res = post(`/projects/${acc.project_id}/formation-runs`, { preset: 'balanced' }, 'formation_start');
  const accepted = ok(res, 'formation run accepted', (r) => r.status === 202 && body(r).run_id);
  ops.formation.add(1);
  if (accepted) {
    const runId = body(res).run_id;
    let status = body(res).status;
    while (!FINAL.includes(status) && Date.now() - started < 60000) {
      sleep(0.5);
      const poll = get(`/formation-runs/${runId}`, 'formation_poll');
      if (poll.status === 200) status = body(poll).status;
    }
    ok(res, 'formation run finished', () => status === 'SUCCEEDED' || status === 'INFEASIBLE');
    formationE2E.add(Date.now() - started);
  }
  const wait = 20 - (Date.now() - started) / 1000;
  if (wait > 0) sleep(wait);
}
