const name='growth-static-v1',files=['/static/offline.html','/static/images/logo.svg','/static/css/main.css','/static/images/icons.svg'];
self.addEventListener('install',e=>e.waitUntil(caches.open(name).then(c=>c.addAll(files))));
self.addEventListener('fetch',e=>{let url=new URL(e.request.url);if(e.request.method!=='GET'||url.origin!==self.location.origin)return;
if(files.includes(url.pathname))e.respondWith(fetch(e.request).catch(()=>caches.match(url.pathname)));
else if(e.request.mode==='navigate')e.respondWith(fetch(e.request).catch(()=>caches.match('/static/offline.html')))})
