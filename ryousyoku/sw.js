const CACHE_NAME = 'ryousyoku-cache-v7';
const DATA_CACHE_NAME = 'ryousyoku-data-cache-v7';

// キャッシュする静的アセット
const STATIC_ASSETS = [
  './',
  './index.html',
  './terms.html',
  './about.html',
  './css/style.css',
  './js/main.js',
  './images/icon.svg'
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => {
      return cache.addAll(STATIC_ASSETS);
    })
  );
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keyList) => {
      return Promise.all(keyList.map((key) => {
        if (key !== CACHE_NAME && key !== DATA_CACHE_NAME) {
          return caches.delete(key);
        }
      }));
    })
  );
  self.clients.claim();
});

self.addEventListener('fetch', (event) => {
  const url = new URL(event.request.url);

  // 1. JSONデータ (menus.json / data/parsed/*.json) はネットワーク優先 (Network First, fallback to cache)
  // 常に最新の献立情報を取得するが、オフライン時はキャッシュを表示
  if (url.pathname.endsWith('.json')) {
    event.respondWith(
      fetch(event.request)
        .then((response) => {
          return caches.open(DATA_CACHE_NAME).then((cache) => {
            cache.put(event.request, response.clone());
            return response;
          });
        })
        .catch(() => {
          return caches.match(event.request);
        })
    );
    return;
  }

  // 2. 画像(PNG)やPDF はキャッシュ優先 (Cache First, fallback to network)
  // 一度読み込んだ画像やPDFは通信せずに爆速で表示・オフライン対応
  if (url.pathname.includes('/images/') || url.pathname.includes('/files/')) {
    event.respondWith(
      caches.match(event.request).then((cachedResponse) => {
        if (cachedResponse) {
          return cachedResponse;
        }
        return fetch(event.request).then((networkResponse) => {
          return caches.open(DATA_CACHE_NAME).then((cache) => {
            cache.put(event.request, networkResponse.clone());
            return networkResponse;
          });
        }).catch(() => {
          // オフライン＆未キャッシュ時のフォールバック(必要に応じて)
        });
      })
    );
    return;
  }

  // 3. その他のファイル(HTML, CSS, JS) は Stale-While-Revalidate
  // キャッシュを即座に返しつつ、裏でネットワークから最新版を取得してキャッシュを更新
  event.respondWith(
    caches.match(event.request).then((cachedResponse) => {
      const fetchPromise = fetch(event.request).then((networkResponse) => {
        caches.open(CACHE_NAME).then((cache) => {
          cache.put(event.request, networkResponse.clone());
        });
        return networkResponse;
      }).catch(() => {
        // オフライン時は何もしない
      });
      return cachedResponse || fetchPromise;
    })
  );
});
