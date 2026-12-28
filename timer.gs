/* Reliable timer for the Multibagger autotrader.
   Runs in your Google account every 5 minutes. It starts each GitHub run on time, checks that the run was recorded,
   tries again if it was not, and emails you if it still fails. GitHub's own schedule stays on as a backup.

   Setup: Project Settings > Script properties > add GITHUB_TOKEN. Then run start() once. */
const REPO = 'akhilchugh/multibagger-autotrader';
const SLOTS = [ // India time: planned start, last useful start
  { name: 'morning', from: '09:37', to: '11:20' },
  { name: 'midday', from: '12:07', to: '13:50' },
  { name: 'afternoon', from: '14:37', to: '15:22' },
  { name: 'close', from: '16:07', to: '20:00' }
];
const TRIES = 3, WAIT_MIN = 12; // tries per slot, and minutes to let a run finish before trying again

function start() {
  ScriptApp.getProjectTriggers().forEach(t => { if (t.getHandlerFunction() === 'tick') ScriptApp.deleteTrigger(t); });
  startRun_(); // proves the token works; a repeat run never trades twice
  ScriptApp.newTrigger('tick').timeBased().everyMinutes(5).create();
  Logger.log('CONFIRMED: GitHub accepted a run and the timer is on. Check the Actions page: a new Autotrader run should be there.');
}

function stop() { ScriptApp.getProjectTriggers().forEach(t => ScriptApp.deleteTrigger(t)); Logger.log('Timer is off.'); }

function tick() {
  const now = new Date(), f = p => Utilities.formatDate(now, 'Asia/Kolkata', p), day = f('yyyy-MM-dd'), time = f('HH:mm');
  if (Number(f('u')) > 5) return;
  const slot = SLOTS.find(s => time >= s.from && time <= s.to);
  if (!slot) return;
  const store = PropertiesService.getScriptProperties(), key = 'slot', old = JSON.parse(store.getProperty(key) || '{}');
  const mine = old.id === day + slot.name ? old : { id: day + slot.name, tries: 0, last: 0 };
  if (mine.done || now.getTime() - mine.last < WAIT_MIN * 60000) return;
  const save = () => store.setProperty(key, JSON.stringify(mine));
  try {
    if ((file_('config.json').holidays || []).indexOf(day) >= 0 || file_('data/state.json').runs.some(r => r.date === day && r.slot === slot.name)) { mine.done = true; return save(); }
    if (mine.tries >= TRIES) {
      mine.done = true; save();
      return warn_('The ' + slot.name + ' run was started ' + TRIES + ' times today but was not recorded. Open https://github.com/' + REPO + '/actions to see why.');
    }
    mine.tries++; mine.last = now.getTime(); save();
    startRun_();
  } catch (e) {
    if (mine.tries >= TRIES || /40[134]/.test(e.message)) { mine.done = true; save(); warn_('The ' + slot.name + ' run could not be started: ' + e.message + '. If this says 401 or 403, the GitHub token has expired or lacks permission.'); }
    else { mine.tries++; mine.last = now.getTime(); save(); }
  }
}

function startRun_() { call_('/actions/workflows/trade.yml/dispatches', { method: 'post', contentType: 'application/json', payload: JSON.stringify({ ref: 'main' }) }); }
function file_(path) { return JSON.parse(call_('/contents/' + path + '?ref=main', { headers: { Accept: 'application/vnd.github.raw+json' } })); }
function call_(path, o) {
  const token = PropertiesService.getScriptProperties().getProperty('GITHUB_TOKEN');
  if (!token) throw new Error('GITHUB_TOKEN is missing in Script properties');
  const r = UrlFetchApp.fetch('https://api.github.com/repos/' + REPO + path, Object.assign({}, o, { muteHttpExceptions: true, headers: Object.assign({ Accept: 'application/vnd.github+json', Authorization: 'Bearer ' + token.trim() }, o.headers || {}) }));
  if (r.getResponseCode() >= 300) throw new Error('GitHub answered ' + r.getResponseCode());
  return r.getContentText();
}
function warn_(text) { MailApp.sendEmail(Session.getEffectiveUser().getEmail(), 'Autotrader needs attention', text); }
