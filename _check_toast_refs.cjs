const fs = require('fs');
const path = require('path');
const base = 'D:/Desktop/skillsphere-app/frontend/src';
const hits = [];
function walk(d){
  for(const e of fs.readdirSync(d,{withFileTypes:true})){
    const p = path.join(d,e.name);
    if(e.isDirectory()) walk(p);
    else if(/\.(jsx?|tsx|js|mjs|ts)$/.test(e.name)){
      const t = fs.readFileSync(p,'utf8');
      if(/showToast|showError|useToast|sonner|react-hot-toast|from ["']\.\.\/lib\/toast\.js["']|from ["']\.\.\/\.\.\/lib\/toast\.js["']/.test(t)){
        hits.push(p.replace(/\\/g,'/').replace('D:/Desktop/skillsphere-app/frontend/src/',''));
      }
    }
  }
}
walk(base);
console.log(hits.join('\n'));
