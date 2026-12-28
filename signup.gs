/* Sign-up list for the Multibagger autotrader. Lives in a private Google Sheet.
   Run setup() once, then deploy as a web app. New people must confirm by email, and you approve them in the sheet. */
const APPROVE_FIRST = true; // false = confirmed people get emails without your approval
const TOPICS = ['daily', 'alerts', 'trades'];
const HEAD = ['email', 'topics', 'status', 'approved', 'token', 'asked_for', 'created', 'last_request'];

function setup() {
  const sh = sheet_();
  if (sh.getLastRow() === 0) sh.appendRow(HEAD);
  const props = PropertiesService.getScriptProperties();
  if (!props.getProperty('KEY')) props.setProperty('KEY', Utilities.getUuid() + Utilities.getUuid());
  MailApp.getRemainingDailyQuota(); // asks for permission to send the confirmation emails
  Logger.log('SUBSCRIBERS_KEY: ' + props.getProperty('KEY'));
}

function doPost(e) {
  const p = (e && e.parameter) || {};
  const lock = LockService.getScriptLock();
  lock.waitLock(20000);
  try {
    if (p.action === 'list') return list_(p);
    if (p.action === 'signup') return signup_(p);
    if (p.action === 'confirm') return confirm_(p);
    if (p.action === 'unsubscribe') return unsubscribe_(p);
    return json_({ ok: false });
  } finally { lock.releaseLock(); }
}

// Links in emails open a page with a button, so mail scanners that open links change nothing.
function doGet(e) {
  const p = (e && e.parameter) || {};
  const a = p.a === 'unsubscribe' ? 'unsubscribe' : p.a === 'confirm' ? 'confirm' : '';
  if (!a || !/^[0-9a-f-]{36}$/.test(p.t || '')) return page_('This link is not valid.');
  const label = a === 'confirm' ? 'Confirm my emails' : 'Unsubscribe me';
  return page_('<form method="post" target="_top" action="' + ScriptApp.getService().getUrl() + '"><input type="hidden" name="action" value="' + a +
    '"><input type="hidden" name="t" value="' + p.t + '"><button style="font:18px Arial;padding:14px 22px">' + label + '</button></form>');
}

function signup_(p) {
  const same = json_({ ok: true }); // same answer for everyone, so nobody can test whether an address is on the list
  if (p.website) return same; // hidden field that only bots fill in
  const email = String(p.email || '').trim().toLowerCase();
  const topics = String(p.topics || '').split(',').filter(t => TOPICS.indexOf(t) >= 0);
  if (!/^[a-z0-9][a-z0-9._%+-]*@[a-z0-9-]+(\.[a-z0-9-]+)*\.[a-z]{2,}$/.test(email) || email.length > 200 || !topics.length) return json_({ ok: false, error: 'Check the email address and pick at least one email.' });
  const rows = rows_(), now = Date.now(), old = rows.find(r => r.email === email);
  if (old && now - new Date(old.last_request).getTime() < 3600e3) return same; // one confirmation an hour per address
  if (MailApp.getRemainingDailyQuota() < 5) return json_({ ok: false, error: 'Too many sign-ups today. Please try again tomorrow.' });
  const token = old ? old.token : Utilities.getUuid(), stamp = new Date(now).toISOString();
  if (old) { set_(old.row, 'asked_for', topics.join(',')); set_(old.row, 'last_request', stamp); }
  else sheet_().appendRow([email, '', 'waiting', !APPROVE_FIRST, token, topics.join(','), stamp, stamp]);
  MailApp.sendEmail(email, 'Confirm your Multibagger autotrader emails', 'Someone asked for these emails at this address. To start them, open this link and press the button:\n\n' +
    ScriptApp.getService().getUrl() + '?a=confirm&t=' + token + '\n\nIf it was not you, ignore this message and nothing will be sent.', { name: 'Multibagger autotrader' });
  return same;
}

function confirm_(p) {
  const r = rows_().find(r => r.token === p.t);
  if (!r) return page_('This link is no longer valid. Please sign up again.');
  if (r.asked_for) set_(r.row, 'topics', r.asked_for);
  set_(r.row, 'asked_for', '');
  set_(r.row, 'status', 'confirmed');
  if (r.approved === true) return page_('Done. Your emails start on the next trading day.');
  if (r.status !== 'confirmed') MailApp.sendEmail(Session.getEffectiveUser().getEmail(), 'New subscriber to approve', r.email + ' confirmed. To start their emails, set "approved" to TRUE in the sheet:\n' + SpreadsheetApp.getActive().getUrl());
  return page_('Thanks, your address is confirmed. Emails start once the owner approves your request.');
}

function unsubscribe_(p) {
  const r = rows_().find(r => r.token === p.t);
  if (r) sheet_().deleteRow(r.row);
  return page_('You are unsubscribed and your address has been deleted.');
}

function list_(p) {
  const key = PropertiesService.getScriptProperties().getProperty('KEY');
  if (!key || p.key !== key) return json_({ ok: false });
  return json_({ ok: true, subscribers: rows_().filter(r => r.status === 'confirmed' && r.approved === true).map(r => ({ email: r.email, topics: String(r.topics).split(','), token: r.token })) });
}

function sheet_() { return SpreadsheetApp.getActive().getSheets()[0]; }
function rows_() {
  return sheet_().getDataRange().getValues().slice(1).map((v, i) => { const o = { row: i + 2 }; HEAD.forEach((h, k) => o[h] = v[k]); return o; });
}
function set_(row, col, v) { sheet_().getRange(row, HEAD.indexOf(col) + 1).setValue(v); }
function json_(o) { return ContentService.createTextOutput(JSON.stringify(o)).setMimeType(ContentService.MimeType.JSON); }
function page_(h) { return HtmlService.createHtmlOutput('<div style="font:18px/1.5 Arial;max-width:520px;margin:60px auto;padding:0 16px">' + h + '</div>').setTitle('Multibagger autotrader').addMetaTag('viewport', 'width=device-width, initial-scale=1'); }
