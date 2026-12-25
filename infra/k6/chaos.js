// The light load under each chaos scenario (D461, D496): 20 users of the mixed teams for
// CHAOS_SECONDS, think 1–2 s; 60 % search, 25 % dashboard, 10 % comment, 5 % task move. No
// thresholds here: `scripts/chaos.py` reads every request from k6's JSON output and judges the
// scenario's window by D457's rule for it.
import { sleep } from 'k6';
import { account, baseOptions, comment, dashboard, moveTask, search, think } from './lib.js';

const SECONDS = Number(__ENV.CHAOS_SECONDS || 150);

export const options = {
  ...baseOptions,
  scenarios: {
    users: { executor: 'constant-vus', vus: 20, duration: `${SECONDS}s`, exec: 'users' },
  },
};

export function users() {
  const acc = account('mixed');
  const r = Math.random() * 100;
  if (acc.role === 'CLIENT') {
    if (r < 70) search(acc);
    else dashboard(acc);
  } else if (r < 60) search(acc);
  else if (r < 85) dashboard(acc);
  else if (r < 95) comment(acc);
  else moveTask(acc);
  sleep(think(1, 2));
}
