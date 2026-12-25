// Gestaltung. Flächen und Schrift kommen vom HA-Design, eigene Farben haben nur die Themen.
const HUES = {
  heating: ["#b23f2e", "#f0907f"], light: ["#8f6200", "#f0bf55"], security: ["#4a50a0", "#a9b0f5"], energy: ["#1d7a4b", "#6fd3a0"], shade: ["#3a6c88", "#93c3dd"],
  media: ["#7b4396", "#d3a3ea"], garden: ["#4a7328", "#a4d07a"], voice: ["#0d7078", "#6fd0d8"], system: ["#4e5b69", "#b3c0cd"], other: ["#77613f", "#d6bd96"],
};
const hues = (i, pre = "") => Object.entries(HUES).map(([k, v]) => `${pre}.c-${k}{--c:${v[i]}}`).join("");

export const FLOW = `
.flow{display:block;max-width:100%;overflow:visible}
.flow .edge path{fill:none;stroke:var(--wire);stroke-width:1.75}
.flow .edge path.soft{stroke-dasharray:4 4}
.flow .edge path.head{fill:var(--wire);stroke:none}
.flow .node rect{fill:var(--node);stroke:var(--wire);stroke-width:1}
.flow .node text{fill:var(--ink);font:500 13.5px Roboto,"Noto Sans",sans-serif}
.flow .node text.kind{fill:var(--ink2);font-weight:400;font-size:12px}
.flow .k-automation rect,.flow .k-script rect,.flow .k-scene rect{fill:var(--c);stroke:var(--c)}
.flow .k-automation text,.flow .k-script text,.flow .k-scene text,.flow .k-automation text.kind,.flow .k-script text.kind,.flow .k-scene text.kind{fill:var(--onc)}
.flow .k-message rect,.flow .k-trigger rect{stroke-dasharray:2 3;stroke-width:1.5}
.flow .k-external rect{stroke-dasharray:5 4}
`;

export const PRINT = `
@page{size:A4;margin:18mm 16mm}
:root{--ink:#1a2229;--ink2:#4f5b65;--wire:#76838e;--node:#fff;--onc:#fff}
*{box-sizing:border-box}
body{margin:0;color:var(--ink);font:10.5pt/1.5 Roboto,"Noto Sans","Segoe UI",sans-serif;-webkit-print-color-adjust:exact;print-color-adjust:exact}
h1,h2,h3,h4{font-family:"Iowan Old Style","Palatino Linotype",Palatino,"Noto Serif",Georgia,serif;line-height:1.2;break-after:avoid;margin:0}
h1{font-size:28pt;margin:8mm 0 4mm}h2{font-size:19pt}h3{font-size:12.5pt;margin:5mm 0 1.5mm}h4{font-size:10.5pt;margin:2mm 0 1mm}
p{margin:0 0 2mm;orphans:3;widows:3;overflow-wrap:anywhere;white-space:pre-line}
.blank{height:26mm;border:.3mm solid var(--wire);border-radius:2mm}article.emergency .part{break-inside:avoid}article.emergency ol li{margin-bottom:1.5mm}
.title{break-after:page;padding-top:18mm}.title .house{width:100%;height:auto}.title p{max-width:140mm;font-size:12pt}
.toc{break-after:page}.toc ol{padding-left:9mm}.toc li{padding:1mm 0 1mm 1mm}.toc dl{margin-top:10mm;display:grid;grid-template-columns:55mm 1fr;gap:1.5mm}.toc dd{margin:0}
article{break-before:page}.toc+article{break-before:auto}
.ahead{display:flex;align-items:center;gap:5mm;border-bottom:.6mm solid var(--c);padding-bottom:3mm}.vig{width:24mm;height:24mm}
.small,small{font-size:9pt;color:var(--ink2)}code,pre{font-size:8.5pt;overflow-wrap:anywhere;white-space:pre-wrap}
.origin{font-size:8.5pt;color:var(--ink2);white-space:nowrap}.origin .ic{width:9pt;height:9pt;vertical-align:-1.5pt;margin-right:2pt}
.ic{fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}.stale .ic{width:10pt;height:10pt}
.flow{height:auto}figure{margin:0}.part{border-top:.2mm solid #c5ccd2;margin-top:5mm}
ul,ol{margin:0;padding-left:5mm}.steps ol{list-style:none;padding:0}.steps li ol{padding-left:6mm;border-left:.3mm solid #bbb;margin-left:1mm}.mark{display:none}.steps li p{margin:0 0 1mm}.scard{break-inside:avoid}.no{color:var(--ink2);margin-right:2mm}.off{text-decoration:line-through}.hints{color:var(--ink2)}.tag{font-size:8.5pt;margin-left:2mm}
${hues(0)}`;

export const CSS = `
:host{display:block;height:100vh;height:100dvh;overflow:auto;overscroll-behavior:contain;position:relative;box-sizing:border-box;
--ink:var(--primary-text-color,#17212a);--ink2:var(--secondary-text-color,#5d6872);--page:var(--primary-background-color,#fafafa);
--card:var(--ha-card-background,var(--card-background-color,#fff));--line:var(--divider-color,#d9dee2);
--accent:#0b6170;--onaccent:#fff;--warm:#8a5a00;--bad:#b3261e;--good:#1d7a4b;--onc:#fff;--wire:#7d8a95;--node:var(--card-background-color,#fff);--tint:rgba(11,97,112,.08);--bar:rgba(250,250,250,.86);
--serif:"Iowan Old Style","Palatino Linotype",Palatino,"Noto Serif",Georgia,serif;
background:var(--lovelace-background,var(--page));color:var(--ink);font-family:var(--ha-font-family-body,Roboto,"Noto Sans","Segoe UI",sans-serif);font-size:16px;line-height:1.5;-webkit-text-size-adjust:100%;color-scheme:light}
:host([dark]){--accent:#7fd0dc;--onaccent:#06262c;--warm:#f0bf55;--bad:#ff9b90;--good:#6fd3a0;--onc:#10181f;--wire:#8996a2;--tint:rgba(127,208,220,.12);--bar:rgba(17,17,17,.82);color-scheme:dark}
@supports (color:color-mix(in srgb,red,blue)){:host{--bar:color-mix(in srgb,var(--page) 84%,transparent)}}
${hues(0)}${hues(1, ":host([dark]) ")}
*,*::before,*::after{box-sizing:border-box}
[hidden]{display:none!important}
.wrap{container-type:inline-size;min-height:100%;display:flow-root}
main{max-width:1180px;margin:0 auto;padding:0 28px calc(64px + env(safe-area-inset-bottom));outline:none}
h1,h2,h3,h4,p,ul,ol,dl,dd,figure,fieldset,blockquote{margin:0;padding:0;border:0}
ul,ol{list-style:none}
h1,h2{font-family:var(--serif);font-weight:600;letter-spacing:-.01em;text-wrap:balance;overflow-wrap:anywhere;hyphens:auto}
h1{font-size:clamp(1.8rem,1.2rem + 2.2cqi,2.7rem);line-height:1.12}
h2{font-size:1.45rem;line-height:1.25}
h3{font-size:1.02rem;font-weight:600;line-height:1.35;overflow-wrap:anywhere}
p{overflow-wrap:anywhere}
small{font-size:.84rem;color:var(--ink2)}
code,pre{font-family:var(--ha-font-family-code,ui-monospace,"Roboto Mono",Menlo,monospace);font-size:.84rem;overflow-wrap:anywhere}
code{color:var(--ink2)}
pre{white-space:pre-wrap;margin:8px 0 0;padding:12px 14px;border-radius:8px;background:var(--tint);max-height:420px;overflow:auto}
a,.aslink{color:var(--accent);text-decoration:underline;text-decoration-color:transparent;text-underline-offset:3px;overflow-wrap:anywhere}
a{text-decoration-color:color-mix(in srgb,currentColor 35%,transparent)}
a:hover,.aslink:hover{text-decoration-color:currentColor}
button,input,select,textarea{font:inherit;color:inherit}
button{cursor:pointer}button:disabled{cursor:default;opacity:.5}
.aslink{background:none;border:0;padding:0;text-align:left;text-decoration-color:color-mix(in srgb,currentColor 35%,transparent)}
:focus-visible{outline:3px solid var(--accent);outline-offset:2px;border-radius:6px}
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
.ic{width:20px;height:20px;flex:none;fill:none;stroke:currentColor;stroke-width:1.75;stroke-linecap:round;stroke-linejoin:round}
.btn{display:inline-flex;align-items:center;justify-content:center;gap:8px;min-height:42px;padding:8px 16px;border-radius:10px;border:1px solid var(--line);background:var(--card);color:var(--ink);text-decoration:none;font-weight:500;font-size:.95rem;line-height:1.25;text-align:center}
.btn:hover{border-color:var(--accent)}
.btn.main{background:var(--accent);color:var(--onaccent);border-color:var(--accent)}
.btn.quiet{background:none;border-color:transparent;color:var(--accent);padding-inline:10px}
.btn.quiet:hover{background:var(--tint)}
.btn.bad{color:var(--bad)}
.btn .ic{width:18px;height:18px}
.row{display:flex;flex-wrap:wrap;align-items:center;gap:10px}
.round{width:44px;height:44px;border-radius:50%;border:0;background:none;display:grid;place-items:center;flex:none}
.round:hover{background:var(--tint)}
input[type=text],input[type=search],select,textarea{width:100%;min-height:44px;padding:9px 12px;border-radius:10px;border:1px solid var(--wire);background:var(--card-background-color,#fff)}
textarea{resize:vertical;line-height:1.5}
input[type=checkbox],input[type=radio]{width:20px;height:20px;accent-color:var(--accent);flex:none;margin:2px 0 0}
::placeholder{color:var(--ink2);opacity:1}
summary{cursor:pointer;list-style:none}summary::-webkit-details-marker{display:none}

.bar{position:sticky;top:0;z-index:5;display:flex;align-items:center;gap:6px;padding:calc(6px + env(safe-area-inset-top)) 16px 6px;min-height:56px;background:var(--bar);border-bottom:1px solid var(--line)}
@supports (backdrop-filter:blur(1px)){.bar{backdrop-filter:blur(12px)}}
.brand{font-family:var(--serif);font-size:1.3rem;font-weight:600;color:var(--ink);text-decoration:none;padding:6px 14px 6px 12px;white-space:nowrap}
.bar nav{display:flex;gap:2px;min-width:0;overflow-x:auto;scrollbar-width:none}
.bar nav a{color:var(--ink);text-decoration:none;padding:10px 12px;border-radius:10px;white-space:nowrap;font-size:.95rem}.bar nav a{padding-inline:9px}
.bar{flex-wrap:wrap;gap:0 6px;padding-bottom:0}.bar nav{order:9;flex-basis:100%}
.filters.three{grid-template-columns:2fr 1fr 1fr}.filters.one{grid-template-columns:1fr}.listing{display:grid;gap:22px}.listing h2{scroll-margin-top:130px}.listing h2:focus{outline:none}.listing{grid-template-columns:minmax(0,1fr)}.jump .chip{max-width:100%;overflow:hidden;text-overflow:ellipsis;text-align:left;font-family:inherit;cursor:pointer;min-height:36px}.listing h2{overflow-wrap:anywhere}.results small.facts,.tree small.facts{color:var(--ink2);font-size:.86rem;display:block;overflow-wrap:anywhere}
.ebox{padding:14px 18px;display:grid;gap:12px}.erow{display:grid;grid-template-columns:170px minmax(0,1fr);gap:4px 18px}.erow>b{color:var(--ink2);font-weight:500}.tree{list-style:none;padding:0;margin:0;display:grid;gap:10px}.tree .tree{margin:6px 0 4px 6px;padding-left:16px;border-left:2px solid var(--wire)}.tree p{color:var(--ink2);font-size:.94rem;margin:2px 0}.tree summary{color:var(--accent);cursor:pointer;padding:4px 0;font-size:.92rem}.live-v{margin-left:10px;font-variant-numeric:tabular-nums;color:var(--ink2)}
.bar nav a:hover{background:var(--tint)}
.bar nav a[aria-current]{color:var(--accent);font-weight:600;box-shadow:inset 0 -3px 0 -0px var(--accent);border-radius:10px 10px 0 0}
.find{position:relative;margin-left:auto;flex:0 1 250px;min-width:120px}
.find .ic{position:absolute;left:12px;top:12px;color:var(--ink2);pointer-events:none}
.find input{padding-left:40px;border-radius:22px;border-color:var(--line)}
.popwrap{position:relative}
.pop{position:absolute;right:0;top:50px;min-width:240px;padding:6px;border-radius:14px;background:var(--card-background-color,#fff);border:1px solid var(--line);box-shadow:0 10px 30px rgba(0,0,0,.22);z-index:9}
.pop>*{display:flex;width:100%;align-items:center;gap:12px;padding:11px 12px;border:0;border-radius:9px;background:none;color:var(--ink);text-decoration:none;text-align:left}
.pop>*:hover{background:var(--tint)}
.skip{position:absolute;left:-999px}.skip:focus{left:12px;top:8px;background:var(--card-background-color,#fff);padding:10px;z-index:10}
.strip{display:flex;align-items:center;gap:14px;padding:6px 28px;background:var(--tint);font-size:.92rem}
.track{flex:1;height:6px;border-radius:3px;background:var(--line);overflow:hidden}
.fill{height:100%;width:0;background:var(--accent);border-radius:3px;transition:width .4s}
.pc{min-width:3.2em;text-align:right;font-variant-numeric:tabular-nums}
.strip.lost{background:none;border-bottom:1px solid var(--warm)}.strip.lost .ic{color:var(--warm)}
.toasts{position:fixed;left:0;right:0;bottom:calc(20px + env(safe-area-inset-bottom));display:grid;justify-items:center;gap:8px;pointer-events:none;z-index:20}
.toast{display:flex;gap:10px;align-items:center;max-width:min(560px,92vw);padding:11px 18px;border-radius:12px;background:#1f2a33;color:#fff;box-shadow:0 8px 24px rgba(0,0,0,.3)}
.toast.bad{background:#8c1d18}

.hero{display:grid;grid-template-columns:minmax(260px,5fr) 8fr;gap:8px 28px;align-items:center;padding:18px 0 8px}
.intro{display:grid;gap:16px;align-content:center}
.lead{font-family:var(--serif);font-size:1.12rem;line-height:1.6}
.facts{display:flex;flex-wrap:wrap;gap:4px 18px;color:var(--ink2);font-size:.92rem}
.prose{max-width:68ch;white-space:pre-line}
.house{width:100%;height:auto;display:block}
.map{position:relative}
.spot{position:absolute;transform:translate(-19px,-50%);display:flex;align-items:center;gap:7px;max-width:172px;min-height:38px;padding:3px 13px 3px 4px;border-radius:19px;border:0;background:var(--card-background-color,#fff);color:var(--ink);text-decoration:none;font-size:.86rem;font-weight:500;line-height:1.15;box-shadow:0 2px 8px rgba(10,25,40,.28);text-align:left}
.spot:hover,.spot:focus-visible{z-index:3;box-shadow:0 0 0 2px var(--c),0 4px 14px rgba(10,25,40,.35)}
.spot .dot{width:30px;height:30px;border-radius:50%;background:var(--c);color:var(--onc);display:grid;place-items:center;flex:none;--mdc-icon-size:18px}
.spot .lab{overflow:hidden;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow-wrap:anywhere}
.spot .num{color:var(--ink2);font-variant-numeric:tabular-nums}
.notice{display:flex;align-items:center;gap:14px;margin-top:18px;padding:12px 16px;border-radius:12px;border:1px solid var(--warm);background:var(--card)}
.notice>.ic{color:var(--warm);width:24px;height:24px}.notice.bad{border-color:var(--bad)}.notice.bad>.ic{color:var(--bad)}
.notice>div{flex:1;min-width:0}.notice p{font-size:.93rem;color:var(--ink2)}
.h2row{display:flex;align-items:center;justify-content:space-between;gap:12px;min-height:44px}
.home>.h2row{margin-top:14px;scroll-margin-top:114px}
#topics,#coverage,.sec{scroll-margin-top:114px}#topics{outline:none}
.tiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(290px,1fr));gap:14px;margin-top:8px}
.tile{display:grid;grid-template-columns:92px 1fr;gap:12px;align-items:center;padding:12px 16px 12px 10px;border-radius:var(--ha-card-border-radius,14px);background:var(--card);border:1px solid var(--line);color:var(--ink);text-decoration:none;min-height:124px;position:relative}
.tile:hover{border-color:var(--c)}
.tile h3{hyphens:auto;color:var(--c);font-size:1.06rem;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.tile p{font-size:.9rem;line-height:1.4;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;margin:2px 0 5px}
.tile>div{min-width:0}
.vig{width:92px;height:92px;object-fit:contain;display:block}
.foot{display:flex;flex-wrap:wrap;gap:2px 14px;font-size:.84rem;color:var(--ink2)}
.oq{display:inline-flex;gap:4px;align-items:center;color:var(--warm)}.oq .ic{width:15px;height:15px}
.cols{display:grid;grid-template-columns:1fr 1fr;gap:20px 44px;margin-top:40px}
.cols>div{display:grid;gap:28px;align-content:start}
.cols>section>h2{min-height:44px;display:flex;align-items:center}
.sub{color:var(--ink2);font-size:.93rem;margin-bottom:12px}
.none{color:var(--ink2);display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.none .ic{width:18px;height:18px}
.pager{margin-top:6px;color:var(--ink2);font-size:.92rem}.pager a{margin-left:auto}
.room{scroll-margin-top:130px}.question,.finding,.obj,.room{background:var(--card);border:1px solid var(--line);border-radius:var(--ha-card-border-radius,14px)}
.question{padding:16px 18px;display:grid;gap:10px;border-left:4px solid var(--warm)}
.question .ask{font-weight:600}.question .about{font-size:.9rem;margin-top:-6px}
blockquote,.reason.guess{border-left:3px dashed var(--warm)!important;padding:2px 0 2px 14px!important}
.origin{display:inline-flex;align-items:center;gap:4px;font-family:var(--ha-font-family-body,Roboto,"Noto Sans",sans-serif);font-size:.8rem;line-height:1.3;color:var(--ink2);white-space:nowrap;vertical-align:baseline}
.origin .ic{width:14px;height:14px;align-self:center}
.o-ai_guess{color:var(--warm)}.o-owner{color:var(--good)}.o-ai{color:var(--accent)}
.tag{display:inline-block;font:500 .78rem/1.3 var(--ha-font-family-body,Roboto,sans-serif);letter-spacing:0;padding:3px 9px;border-radius:7px;background:var(--tint);color:var(--ink2);white-space:nowrap;vertical-align:middle;margin-left:8px}
.tag.bad{color:var(--bad)}
.brief{display:grid;gap:2px}
.brief li{display:flex;gap:10px;padding:8px 0;border-top:1px solid var(--line)}.brief li:first-child{border:0}
.brief a{color:var(--ink)}
.sev{color:var(--ink2);margin-top:2px}.s-warning .sev{color:var(--bad)}.s-hint .sev{color:var(--warm)}
.change{display:grid;grid-template-columns:94px minmax(0,1fr);gap:12px;padding:9px 0;align-items:baseline;border-top:1px solid var(--line)}
.change:first-child{border:0}.change .tag{margin:0;text-align:center}.change h3{font-weight:500}
.t-added .tag{color:var(--good)}.t-removed .tag{color:var(--bad)}.t-changed .tag,.t-renamed .tag{color:var(--accent)}
.change dl{display:grid;grid-template-columns:minmax(70px,130px) minmax(0,1fr);gap:4px 14px;margin-top:4px;font-size:.92rem}
.change dt{color:var(--ink2)}.change del{color:var(--ink2);overflow-wrap:anywhere}.change ins{text-decoration:none;font-weight:500;overflow-wrap:anywhere}
.cover{margin-top:44px;padding-top:26px;border-top:1px solid var(--line);display:grid;gap:12px}
.cv{display:grid;grid-template-columns:repeat(auto-fill,minmax(270px,1fr));gap:10px 28px}
.cv li{display:flex;gap:10px}.cv small{display:block}.cv .ic{margin-top:2px}.cnt{color:var(--ink2);font:400 .95rem var(--ha-font-family-body,Roboto,sans-serif);margin-left:7px}
.cv-ok .ic{color:var(--good)}.cv-partial .ic{color:var(--warm)}.cv-missing .ic{color:var(--bad)}
.cover summary,.quietbox summary,.errbox summary,.steps summary{color:var(--accent);padding:8px 0;font-weight:500}.steps summary{font-size:.92rem;padding:4px 0}
.cover summary::before,.quietbox summary::before,.errbox summary::before,.steps summary::before{content:"";display:inline-block;width:7px;height:7px;border:solid currentColor;border-width:0 2px 2px 0;transform:rotate(-45deg);margin:0 10px 2px 2px}
.cover details[open] summary::before,.quietbox[open]>summary::before,.errbox[open] summary::before,.steps details[open] summary::before{transform:rotate(45deg)}
.ai{display:flex;gap:10px;color:var(--ink2);font-size:.93rem}

.phead{padding:30px 0 22px;display:grid;gap:8px}.phead p{color:var(--ink2);max-width:68ch}
.stack{display:grid;gap:12px}.stack>*{min-width:0}
main section>h2+.chunk{margin-top:10px}main>div>*+section:not([class]){margin-top:32px}
.more{margin:14px auto 0;display:flex}
.finding{display:grid;grid-template-columns:24px minmax(0,1fr);gap:12px;padding:16px 18px}
.finding .ic.sev{width:22px;height:22px}.finding>div{display:grid;gap:6px}.finding p{max-width:76ch}.finding .meta{font-size:.86rem;color:var(--ink2)}
.stack>.change{border:0;background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 16px}
.finding form{flex-wrap:nowrap}
.quietbox{margin-top:24px}.secbody>.quietbox{margin-top:0}.quietbox .chunk{margin-top:8px}
.floor{margin-bottom:26px}.floor h2{margin-bottom:10px}
.roomgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(310px,1fr));gap:12px;align-items:start}
.room[open]{grid-column:1/-1}
.room>summary,.obj>summary{display:flex;align-items:center;gap:14px;padding:12px 16px;min-height:62px;border-radius:14px}
.ricon{width:38px;height:38px;border-radius:10px;background:var(--tint);color:var(--accent);display:grid;place-items:center;flex:none}
.rname,.oname{flex:1;min-width:0;overflow-wrap:anywhere}.rname small,.oname small{display:block}
.chev{color:var(--ink2);transition:transform .15s}details[open]>summary .chev{transform:rotate(180deg)}
.rbody{padding:4px 18px 18px;display:grid;gap:14px}
.plain{display:grid;gap:10px}.plain p{font-size:.92rem;color:var(--ink2);max-width:76ch}
.chips{display:flex;flex-wrap:wrap;gap:8px}
.chip{padding:5px 12px;border-radius:9px;border:1px solid var(--line);color:var(--ink);text-decoration:none;font-size:.88rem;background:var(--card)}
.chip:hover{border-color:var(--accent)}.chip[class*="c-"]{color:var(--c)}
.tabs{display:flex;gap:4px;border-bottom:1px solid var(--line);margin-bottom:18px}
.tabs button{border:0;background:none;padding:11px 16px;color:var(--ink2)}
.tabs [aria-selected=true]{color:var(--accent);font-weight:600;box-shadow:inset 0 -3px 0 var(--accent)}
.filters{display:grid;grid-template-columns:2fr 1fr;gap:14px;margin-bottom:12px}
label{font-size:.9rem;color:var(--ink2);display:grid;gap:5px}label>*{color:var(--ink);font-size:1rem}
.table{margin-top:8px}
.tr{display:grid;grid-template-columns:minmax(0,5fr) minmax(0,2fr) minmax(0,3fr) minmax(0,2fr) 44px;gap:4px 16px;padding:7px 0;border-top:1px solid var(--line);align-items:baseline;font-size:.95rem;content-visibility:auto;contain-intrinsic-size:auto 62px}
.tr>span{overflow-wrap:anywhere}.tr code,.tr small{display:block}
.tr>.round{align-self:center;color:var(--accent)}.plainname{font-weight:500}
.th{border:0;color:var(--ink2);font-size:.88rem;position:sticky;top:100px;background:var(--page);z-index:1;content-visibility:visible}
.inputs+.none{margin-top:14px}.inputs dd .at{display:block;margin-top:2px;overflow-wrap:anywhere}.partlist>section+section{margin-top:34px}.partlist{margin-top:26px}.setup+.setup,.setup~h3,.inputs+h3,.secbody ul+h3,.secbody p+h3{margin-top:18px}.setup h3{margin-bottom:8px}.setup h4{margin:12px 0 4px}.ints{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:12px 28px}.ints small{display:block}
.filters.sift{grid-template-columns:repeat(4,minmax(0,1fr))}.hintrow{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-top:14px;color:var(--ink2)}.hintrow .chip{font:inherit;font-size:.88rem;min-height:36px;cursor:pointer}.results li>.btn,.results p>.btn{display:inline-flex;width:auto;vertical-align:middle;margin-left:4px;min-height:32px;padding:4px 8px}.results li{padding:10px 0;border-top:1px solid var(--line)}.results li:first-child{border:0}.results p{font-size:.92rem;color:var(--ink2);max-width:84ch}

.chead{display:grid;grid-template-columns:auto minmax(0,1fr);gap:24px;align-items:center;padding:22px 0 14px}
.chead>div{display:grid;gap:10px}.chead .row{margin-left:-10px}.chead .row .btn:not(.quiet){margin-left:10px}
.vig.big{width:184px;height:184px}.chead.small .vig{width:120px;height:120px}
.crumb{color:var(--ink2);font-size:.95rem}
.onpage{display:flex;gap:2px;overflow-x:auto;scrollbar-width:none;border-block:1px solid var(--line);margin-bottom:6px}
.onpage button{border:0;background:none;padding:12px 13px;color:var(--ink2);white-space:nowrap;font-size:.93rem}.onpage button:first-child{padding-left:0}
.onpage button:hover{color:var(--accent)}
.sec{display:grid;grid-template-columns:172px minmax(0,1fr);gap:12px 32px;padding:28px 0}
.sec+.sec{margin-top:0!important;border-top:1px solid var(--line)}
.sec>h2{font-size:1.22rem;color:var(--c);line-height:1.35}
.secbody{display:grid;gap:16px;min-width:0;align-content:start}
.sub3{margin-top:8px}
.use{display:grid;gap:2px}.use li{display:grid;grid-template-columns:22px 104px minmax(0,1fr);gap:12px;padding:8px 0;align-items:start}
.use .ic{color:var(--c);margin-top:2px}.ukind{color:var(--ink2)}
.flowbox{min-height:60px}.flowfig figcaption{display:flex;flex-wrap:wrap;gap:4px 22px;margin-top:12px;font-size:.86rem;color:var(--ink2)}.flowfig figcaption span{display:inline-flex;gap:9px;align-items:center}
.flow .go{cursor:pointer}.flow .go:hover rect{stroke:var(--accent);stroke-width:2.5}.flow .go:focus{outline:none}.flow .go:focus-visible rect{stroke:var(--accent);stroke-width:4}
.flow .edge.lane-1 path{opacity:.8}
.objs{display:grid;gap:10px}
.sbody{padding:4px 18px 18px}
.steps{display:grid;gap:16px}.steps h4{font-size:.95rem;font-weight:600;color:var(--c);margin-bottom:4px}
.steps ol{list-style:none;padding:0;margin:0}.rail{display:grid;gap:10px}
.rail>.st{position:relative}.rail>.st:not(:last-child):not(:has(>ol))::before{content:"";position:absolute;left:28px;top:14px;bottom:-14px;width:2px;background:var(--wire);opacity:.55}
.scard{position:relative;display:grid;grid-template-columns:34px minmax(0,1fr);gap:12px;align-items:start;padding:10px 14px 10px 11px;border:1px solid var(--line);border-radius:12px;background:var(--node)}
.scard>div{min-width:0;padding-top:4px}.scard .no{color:var(--ink2);font-variant-numeric:tabular-nums;font-size:.8rem;margin-right:4px}
.mark{--k:var(--wire);width:34px;height:34px;border-radius:50%;display:grid;place-items:center;color:var(--k);border:1.5px solid var(--k);background:var(--node)}.mark .ic{width:18px;height:18px}.mark ha-icon{--mdc-icon-size:19px;display:flex}
.st-trigger>.scard .mark{--k:var(--good)}.st-condition>.scard .mark,.st-guard>.scard .mark,.st-wait>.scard .mark{--k:var(--warm)}
.st-choose>.scard .mark,.st-if>.scard .mark,.st-repeat>.scard .mark,.st-parallel>.scard .mark,.st-case>.scard .mark,.st-else>.scard .mark{--k:var(--accent)}
.st-stop>.scard .mark{--k:var(--bad)}.st-do>.scard .mark,.st-script>.scard .mark,.st-scene>.scard .mark,.st-message>.scard .mark{--k:var(--c)}
.st>.rail,.st>.lanes{margin:10px 0 0 28px;padding-left:18px;border-left:2px solid var(--wire)}
.lanes{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr));gap:12px;align-items:start}
.lane{border:1px dashed var(--wire);border-radius:14px;padding:10px;min-width:0}.lane>.scard{border:0;background:none;padding:0 4px}.lane>.rail{margin:10px 0 0;padding:0;border:0}.lane.yes>.rail{margin:0}
.lane .lanes{grid-template-columns:1fr}.lane .st>.rail,.lane .st>.lanes{margin-left:14px;padding-left:10px}.lane .lane>.rail{margin-left:0;padding-left:0}
.scard.off .say{color:var(--ink2);text-decoration:line-through}.scard .tag{margin-left:8px}
.also{display:grid;gap:8px;margin-top:6px}.also small,.also small a{color:var(--ink2)}.rbody h3{font-size:1rem;margin:4px 0 0}
.snote{border-left:3px solid var(--good);padding-left:12px;margin-top:4px}
.hints{border-left:3px solid var(--line);padding-left:14px;color:var(--ink2);display:grid;gap:4px}.proof summary{font-size:.88rem;padding:4px 0}.proof .limits{font-size:.92rem;color:var(--ink2)}.ai>span{max-width:86ch}.privacy{margin-top:4px}
.todo{list-style:decimal;max-width:72ch;padding-left:1.6em}.todo li{margin-bottom:10px}.question.full{border-left:1px solid var(--line)}.todo li::marker{font-weight:600;color:var(--ink2)}.emergency>section{margin-top:34px}.emergency .ask .prose{margin:6px 0}.inputs dd.bad{display:flex;gap:8px;font-weight:500}.inputs dd.bad .ic{color:var(--warm)}
.inputs{display:grid;grid-template-columns:minmax(90px,220px) minmax(0,1fr);gap:5px 18px;font-size:.93rem}.inputs dt{color:var(--ink2);overflow-wrap:anywhere}
.ents{display:flex;flex-wrap:wrap;gap:2px 14px;font-size:.86rem;margin-top:2px}
.where li{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr) 232px;gap:6px 20px;align-items:center;padding:11px 0;border-top:1px solid var(--line)}.where li:first-child{border:0;padding-top:0}
.wname small,.wsrc code{display:block}.wsrc{font-size:.92rem}
.by{display:grid;gap:8px;margin-bottom:16px}.whys:empty,.notes:empty,.stack:empty{display:none}
.stale{display:flex;gap:8px;color:var(--warm);font-size:.9rem;margin-top:4px}
.limits{display:grid;gap:8px;padding-left:20px;list-style:disc}.limits li::marker{color:var(--c)}
.note{display:grid;gap:8px}.meta{font-size:.88rem;color:var(--ink2)}.notefor{margin-bottom:10px}
.note>.btn,.clash>.btn{justify-self:start}.live{position:sticky;top:100px;z-index:4;background:var(--page)}
.clash{border:1px solid var(--warm);border-radius:12px;padding:14px 16px;display:grid;gap:14px}.clash>p{display:flex;gap:10px;font-weight:500}.clash>p .ic{color:var(--warm)}.clash h4{font-size:.9rem;color:var(--ink2);margin-bottom:4px}.clash .prose{margin-bottom:10px}
.closed li{display:flex;gap:16px;align-items:center;justify-content:space-between;padding:10px 0;border-top:1px solid var(--line)}.closed li:first-child{border:0}.closed .btn{flex:none}
.quote{white-space:pre-line;max-height:140px;overflow:auto}.btn.danger{background:var(--bad);color:var(--onaccent);border-color:var(--bad)}
.links li{display:grid;grid-template-columns:112px minmax(0,1fr);gap:2px 10px;padding:6px 0;font-size:.95rem}.links small{grid-column:2}.etype{color:var(--ink2)}
.two{display:grid;grid-template-columns:1fr 1fr;gap:20px 32px}.two>*{min-width:0}
legend{font-family:var(--serif);font-size:1.25rem;font-weight:600;margin-bottom:8px;padding:0;color:var(--ink)}
.choice{display:flex;gap:12px;padding:9px 0;align-items:flex-start;cursor:pointer}.choice small{display:block}
fieldset .row{margin-top:12px}

dialog{width:min(620px,calc(100vw - 28px));max-height:min(86vh,820px);padding:0;border:1px solid var(--line);border-radius:18px;background:var(--card-background-color,#fff);color:var(--ink);box-shadow:0 24px 70px rgba(0,0,0,.4);overflow:auto}
dialog::backdrop{background:rgba(8,16,24,.5)}
.dhead{display:flex;align-items:center;justify-content:space-between;padding:14px 12px 4px 24px;position:sticky;top:0;background:inherit;z-index:1}
.form,.howto{display:grid;gap:18px;padding:8px 24px 24px}
.howto p{color:var(--ink2)}.howto dl{display:grid;grid-template-columns:auto minmax(0,1fr);gap:8px 18px;font-size:.93rem}.howto .origin{font-size:.9rem}
.form .two{grid-template-columns:minmax(0,1fr) auto}.form .two>div:first-child{display:grid;gap:14px}.pic .vig{width:140px;height:140px}
.danger{border-top:1px solid var(--line);padding-top:16px;display:flex;gap:14px;align-items:center;justify-content:space-between}.danger p{font-size:.9rem;color:var(--ink2)}
.pick{max-height:300px;overflow:auto;border:1px solid var(--line);border-radius:12px;padding:4px 14px 8px}.pick legend{font:500 .9rem var(--ha-font-family-body,Roboto,sans-serif);color:var(--ink2);padding:0 4px;margin:0}
.pick label{display:flex;gap:12px;padding:8px 0;cursor:pointer}.pick span{overflow-wrap:anywhere;min-width:0}.pick small{display:block}

.stage{min-height:calc(100vh - 80px);display:grid;justify-items:center;align-content:center;gap:16px;text-align:center;padding:24px 0}
.stage .house{width:min(600px,100%,72vh)}.stage p{max-width:56ch;color:var(--ink2)}.stage .row{justify-content:center}
.ghost{filter:grayscale(1) opacity(.32)}
.building{position:relative;width:min(600px,100%,72vh)}.building .house{width:100%}.building .done{position:absolute;inset:0;transition:clip-path .5s}
.bigbar{width:min(420px,100%)}.bigbar .row{justify-content:space-between;margin-bottom:8px;font-size:.93rem}
.message{max-width:560px;margin:12vh auto;display:grid;gap:14px;justify-items:start}.message>.ic{width:44px;height:44px;color:var(--accent)}.message p{color:var(--ink2)}
.errbox{text-align:left;max-width:100%}
${FLOW}

@container (max-width:1010px){
 .bar{flex-wrap:wrap;gap:0 4px}.bar nav{order:9;flex-basis:100%;overflow-x:auto;scrollbar-width:none}.find{flex-basis:260px}
 .th,.live{top:104px}#topics,#coverage,.sec{scroll-margin-top:112px}
}
@container (max-width:860px){
 .cols{grid-template-columns:1fr}
 .hero{grid-template-columns:1fr}.map{order:-1;max-width:640px;margin:0 auto;width:100%}
 .sec{grid-template-columns:1fr}
}
@container (max-width:600px){
 main{padding-inline:16px}.bar{padding-inline:8px}.bar nav{gap:0}.bar nav a{padding:10px 5px;font-size:.88rem}
 .find{min-width:0;flex:1 1 90px}.strip{padding-inline:16px}.brand{padding-inline:8px}
 .spot{transform:translate(-50%,-50%);padding:0;min-height:36px;width:36px;justify-content:center;border-radius:50%}.spot .lab,.spot .num{display:none}
 .map{width:calc(100% + 16px);margin-inline:-8px}
 .tiles{grid-template-columns:1fr;gap:10px}.tile{grid-template-columns:76px 1fr;min-height:0;padding-block:10px}.vig{width:76px;height:76px}
 .chead{grid-template-columns:1fr;gap:6px;padding-top:10px}.vig.big{width:128px;height:128px}.chead.small .vig{width:92px;height:92px}
 .use li{grid-template-columns:22px minmax(0,1fr);gap:0 12px}.use .ukind{font-size:.86rem}.use li>span:last-child{grid-column:2}
 .where li{grid-template-columns:1fr}.where .btn{justify-self:start}
 .two,.filters,.filters.three{grid-template-columns:1fr}.erow{grid-template-columns:1fr}.tree .tree{margin-left:2px;padding-left:10px}.filters.sift{grid-template-columns:1fr 1fr}.tr{grid-template-columns:minmax(0,1fr) auto 44px;gap:2px 10px}.tr>span:nth-child(3){display:none}.tr>span:nth-child(4){grid-column:1}.tr>.round{grid-area:1/3/3/4}.th{display:none}
 .change{grid-template-columns:1fr;gap:4px}.change .tag{justify-self:start}.change dl{grid-template-columns:1fr;gap:0}.change dd{margin-bottom:6px}
 .st>.rail,.st>.lanes{margin-left:10px;padding-left:9px}.lane{padding:8px}.scard{gap:9px;padding:8px 10px 8px 8px}.rail>.st:not(:last-child):not(:has(>ol))::before{left:24px}.steps .lane>.rail{margin-left:0;padding-left:0}.notice{flex-wrap:wrap}.roomgrid,.cv{grid-template-columns:1fr}
 .danger{flex-direction:column;align-items:flex-start}.sbody{padding-inline:14px}
}
@media (max-width:600px){.form,.howto{padding-inline:18px}.howto dl{grid-template-columns:1fr;gap:0}.howto dd{margin-bottom:8px}.pic{display:none}}
@media (prefers-reduced-motion:reduce){*,*::before,*::after{transition:none!important;animation:none!important}}
@media print{:host{height:auto;overflow:visible;background:#fff}.bar,.live,.toasts,.onpage,.btn,.more{display:none!important}main{max-width:none;padding:0}.sec,.tile,.scard{break-inside:avoid}.lanes{display:block}.lane{margin-bottom:8px}}
`;
