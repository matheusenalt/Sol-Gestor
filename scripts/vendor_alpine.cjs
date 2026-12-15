const fs = require('node:fs');
const path = require('node:path');
const origin = require.resolve('@alpinejs/csp/dist/cdn.min.js');
const destination = path.join(__dirname, '..', 'app', 'static', 'vendor', 'alpine-csp.min.js');
fs.copyFileSync(origin, destination);
console.log('Alpine CSP copiado para static/vendor (MIT).');
