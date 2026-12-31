const CACHE = 'ops-console-v4';
// The terminal's files are kept once they have been asked for (its view turned on), not fetched
// when this worker is installed: a phone that never opens the terminal never downloads it.
const KEEP = [
  '/static/studio/xterm/xterm.js',
  '/static/studio/xterm/addon-fit.js',
  '/static/studio/xterm/xterm.css'
];
self.addEventListener('install', function (e) { e.waitUntil(self.skipWaiting()); });
self.addEventListener('activate', function (e) {
  e.waitUntil(caches.keys().then(function (keys) {
    return Promise.all(keys.filter(function (k) { return k !== CACHE; }).map(function (k) { return caches.delete(k); }));
  }).then(function () { return self.clients.claim(); }));
});
self.addEventListener('fetch', function (e) {
  if (e.request.method !== 'GET') return;
  var u = new URL(e.request.url);
  // Never cache the live console, its API, or the websocket — only the static shell.
  if (u.pathname.indexOf('/console-') === 0 || u.pathname.indexOf('/studio/console') === 0) return;
  if (KEEP.indexOf(u.pathname) !== -1) {
    e.respondWith(caches.match(e.request).then(function (r) {
      return r || fetch(e.request).then(function (got) {
        if (got && got.ok) { var copy = got.clone(); caches.open(CACHE).then(function (c) { c.put(e.request, copy); }); }
        return got;
      });
    }));
  }
});

// Messages the page wrote down but could not hand over before it was closed or frozen. The browser
// wakes this worker when it has a connection; a failure makes it try again later. The server
// delivers each id once, so the page and this worker may both send the same one.
function outboxAll() {
  return new Promise(function (done) {
    var open = indexedDB.open('con', 1);
    open.onupgradeneeded = function () { open.result.createObjectStore('outbox', { keyPath: 'cid' }); };
    open.onerror = function () { done({ db: null, rows: [] }); };
    open.onsuccess = function () {
      var db = open.result, req = db.transaction('outbox').objectStore('outbox').getAll();
      req.onsuccess = function () { done({ db: db, rows: req.result || [] }); };
      req.onerror = function () { done({ db: db, rows: [] }); };
    };
  });
}
function sendOutbox() {
  return outboxAll().then(function (o) {
    return Promise.all(o.rows.map(function (e) {
      function drop() { try { o.db.transaction('outbox', 'readwrite').objectStore('outbox').delete(e.cid); } catch (x) {} }
      if (Date.now() - e.at > 12 * 3600 * 1000) { drop(); return null; }
      return fetch('/console-api/submit', {
        method: 'POST', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': e.csrf || 'sw' },
        body: JSON.stringify({ text: e.text, cid: e.cid, now: !!e.now, conv: e.conv || undefined })
      }).then(function (r) { if (r.status >= 500 || r.status === 401 || r.status === 403) throw new Error('not taken'); drop(); });
    }));
  });
}
self.addEventListener('sync', function (e) { if (e.tag === 'outbox') e.waitUntil(sendOutbox()); });

// A notification from the console service (a chat finished, needs an answer, or was cut off and
// restarted). A tap opens the chat it is about: in the console if it is already open, else in a
// new window whose address names the chat.
// It carries the console's mark with a disc that says what kind of news it is (finished, a question,
// a problem), a small mark for the phone's status bar, the time it happened, and its own buzz. A
// question stays on a desktop screen until it is looked at. A console with no icons of its own at
// this address shows the notification as the browser draws one without.
var ICONS = '/static/studio/icons/';
var KINDS = { done: [90], ask: [140, 70, 140], warn: [220, 90, 220, 90, 220], info: [70] };
self.addEventListener('push', function (e) {
  var d = {};
  try { d = e.data ? e.data.json() : {}; } catch (x) {}
  var kind = KINDS.hasOwnProperty(d.kind) ? d.kind : 'info';
  var options = {
    body: d.body || '', tag: d.tag || 'console', renotify: true,
    icon: ICONS + 'note-' + kind + '.png', badge: ICONS + 'badge.png',
    timestamp: d.at > 0 ? d.at * 1000 : Date.now(), requireInteraction: kind === 'ask',
    data: { url: d.url || '/studio/console/', chat: d.chat || '', page: d.page || '' } };
  // Word that is there to be read and not to interrupt (a chat pausing on its own background work)
  // makes no sound; a browser refuses a silent notification that also names a buzz.
  if (d.quiet) options.silent = true; else options.vibrate = KINDS[kind];
  e.waitUntil(self.registration.showNotification(d.title || 'Operator console', options)
    // A phone can go weeks without loading the page again. Each notification is a moment the
    // worker is awake anyway: it asks then whether there is a newer one of itself.
    .then(function () { return self.registration.update(); }).catch(function () {}));
});
self.addEventListener('notificationclick', function (e) {
  e.notification.close();
  var d = e.notification.data || {};
  // Word about one of the console's own pages opens that page, and leaves an open chat where it is.
  if (/^\/studio\/console\/[a-z0-9-]+\/$/.test(d.page || '')) { e.waitUntil(self.clients.openWindow(d.page)); return; }
  e.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(function (list) {
    for (var i = 0; i < list.length; i++) {
      if (list[i].url.indexOf('/studio/console') >= 0) { if (d.chat) list[i].postMessage({ console: 'open', chat: d.chat }); return list[i].focus(); }
    }
    return self.clients.openWindow((d.url || '/studio/console/') + (d.chat ? '#chat=' + d.chat : ''));
  }));
});
