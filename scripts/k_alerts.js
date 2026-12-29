// 12/15: 競輪の通知の文を、ページ(ui_page.html)の判定のまま作る。 node scripts/k_alerts.js <ui_page.html> <aite_data.json>  → {レースのk: [文, ...]}
const fs = require('fs');
const src = fs.readFileSync(process.argv[2], 'utf8').split('<script>').slice(1).map(s => s.split('</script>')[0]).join('\n');
const D = JSON.parse(fs.readFileSync(process.argv[3], 'utf8')); global.CFG = {unit: '車'};
const fn = n => { const i = src.indexOf('function ' + n + '('); if (i < 0) return ''; let d = 0, j = src.indexOf('{', i); for (;; j++) { if (src[j] == '{') d++; if (src[j] == '}') { d--; if (!d) break; } } return src.slice(i, j + 1); };
const vi = src.indexOf('var KVP = '); eval(src.slice(vi, src.indexOf('\n', vi)));
eval(['pct', 'kxMkt', 'kxOf', 'kgOf', 'kgAna', 'ktype', 'kgenOf', 'kgenLine', 'nameOf', 'k6Of', 'k6Lines', 'prep', 'kFormLines', 'kOver', 'kSold', 'kHi', 'kCrash', 'kRead', 'kAlertLines'].map(fn).join('\n'));
const out = {}; for (const R of D.races) { try { const L = kAlertLines(R); if (L.length) out[R.k] = L; } catch (e) {} }
console.log(JSON.stringify(out));
