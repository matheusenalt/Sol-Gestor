const fs = require('node:fs');
const path = require('node:path');
const root = path.resolve(__dirname, '..');
let tailwind;
try { tailwind = require('tailwindcss'); }
catch { throw Error('Instale tailwindcss conforme o README antes de gerar o CSS.'); }
const templates = path.join(root, 'app', 'templates');
const classes = new Set();
for (const name of fs.readdirSync(templates).filter(n => n.endsWith('.html'))) {
  const html = fs.readFileSync(path.join(templates, name), 'utf8');
  for (const [, attribute] of html.matchAll(/\bclass="([^"]+)"/g)) {
    for (const token of attribute.split(/\s+/)) {
      if (/^[A-Za-z0-9_:\-/\[\].%]+$/.test(token)) classes.add(token);
    }
  }
}
(async () => {
  const source = fs.readFileSync(path.join(root, 'app', 'static', 'tailwind.input.css'), 'utf8');
  const compilation = await tailwind.compile(source);
  const output = compilation.build([...classes]);
  fs.writeFileSync(path.join(root, 'app', 'static', 'tailwind.css'), output, 'utf8');
  process.stdout.write(`Gerado tailwind.css (${classes.size} classes analisadas)\n`);
})().catch(error => { console.error(error); process.exitCode = 1; });
