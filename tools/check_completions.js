// Sanity check before completions.html is committed: its data parses, its scripts compile, nothing is duplicated.
const fs = require('fs'), path = require('path');
const html = fs.readFileSync(path.join(__dirname, '..', 'completions.html'), 'utf8');
const fail = m => { console.error('FAIL ' + m); process.exit(1); };
const m = html.match(/const D=(\{[\s\S]*?\});\nconst (?:W|ALL)=/);
if (!m) fail('page data not found');
const D = JSON.parse(m[1]);
if (D.wells.length < 2500) fail('only ' + D.wells.length + ' wells on the page');
if (new Set(D.wells.map(w => w.api)).size !== D.wells.length) fail('a well appears twice');
for (const s of html.matchAll(/<script(?![^>]*src=)[^>]*>([\s\S]*?)<\/script>/g)) {
  try { new Function(s[1]); } catch (e) { fail('page script does not compile: ' + e.message); }
}
console.log('ok completions page: ' + D.wells.length + ' wells, ' + Object.keys(D.stages).length + ' with stage rows');
