const paths: Record<string,string> = {
 folder:'<path d="M3 7V5h6l2 3h10v12H3z"/><path d="M12 11v6m-3-3 3-3 3 3"/>',
 layers:'<path d="m3 7 9-5 9 5-9 5zM3 12l9 5 9-5M3 17l9 5 9-5"/>',
 radar:'<circle cx="12" cy="12" r="9"/><path d="m12 12 6-7"/><path d="M8 8a6 6 0 1 0 9 7"/><circle cx="9" cy="15" r="1"/>',
 focus:'<path d="M3 9V4h5m8 0h5v5m0 6v5h-5m-8 0H3v-5"/><circle cx="12" cy="12" r="3"/>',
 expand:'<path d="M4 9V4h5m6 0h5v5m0 6v5h-5m-6 0H4v-5"/>',
 flag:'<path d="M5 21V3m0 1h13l-2 4 2 4H5"/>',
 play:'<path fill="currentColor" stroke="none" d="m7 3 14 9-14 9z"/>',
 pause:'<path fill="currentColor" stroke="none" d="M5 4h5v16H5zm9 0h5v16h-5z"/>',
 back:'<path d="M4 5v14m15-1L7 12l12-7z"/>',next:'<path d="M20 5v14M5 18l12-6L5 5z"/>',
 volume:'<path d="M3 10h4l5-5v14l-5-5H3zm13-2a6 6 0 0 1 0 8m3-11a10 10 0 0 1 0 14"/>',
 mute:'<path d="M3 10h4l5-5v14l-5-5H3zm13 0 5 5m0-5-5 5"/>',
 download:'<path d="M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5"/>',
 users:'<circle cx="9" cy="7" r="3"/><path d="M3 21v-3a6 6 0 0 1 12 0v3m1-14a3 3 0 0 1 0 6m2 2a5 5 0 0 1 3 5"/>',
 chevron:'<path d="m5 9 7 7 7-7"/>',network:'<circle cx="5" cy="16" r="2.5"/><circle cx="12" cy="6" r="2.5"/><circle cx="20" cy="15" r="2.5"/><path d="m7 14 4-6m3 0 4 5"/>',
 scan:'<path d="M3 8V3h5m8 0h5v5m0 8v5h-5m-8 0H3v-5m3-3 4 3 7-8"/>',
 wave:'<path d="M3 10v4m4-8v12m5-16v20m5-16v12m4-8v4"/>',
 search:'<circle cx="10" cy="10" r="6"/><path d="m15 15 5 5"/>',
 record:'<circle fill="currentColor" cx="12" cy="12" r="6"/>',
 pin:'<path d="M19 10c0 5-7 11-7 11S5 15 5 10a7 7 0 1 1 14 0z"/><circle cx="12" cy="10" r="2"/>',
 lock:'<rect x="4" y="10" width="16" height="11" rx="2"/><path d="M7 10V8a5 5 0 0 1 10 0v2"/>',
 target:'<circle cx="12" cy="12" r="7"/><path d="M12 1v5m0 12v5M1 12h5m12 0h5"/>'
}
export const icon=(name:string)=>'<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round">'+(paths[name]??'')+'</svg>'
export const el=<T extends HTMLElement=HTMLElement>(id:string)=>document.getElementById(id) as T
export const select=(id:string)=>el<HTMLSelectElement>(id)
export const input=(id:string)=>el<HTMLInputElement>(id)
export const clock=(n:number)=>{const s=Math.floor(Math.max(0,n)+.00001);return String(Math.floor(s/60)).padStart(2,'0')+':'+String(s%60).padStart(2,'0')}
export const preciseClock=(n:number)=>clock(n)+'.'+String(Math.floor(Math.max(0,n)*100+.0001)%100).padStart(2,'0')
export const esc=(value:unknown)=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]!))
export function verdict(v:string){if(/^(accurate|correct|confirmed)$/i.test(v))return ['accurate','准确'];if(/exaggerat|partial|overstat|deviat/i.test(v))return ['exaggerated','夸张偏差'];if(/false|fatal|wrong|inaccurate|incorrect|misleading|contradict/i.test(v))return ['false','致命误报'];return ['unknown','待核实']}
export function announce(message:string){const box=el('notice');box.textContent=message;box.hidden=!message}
globalThis.document?.querySelectorAll<HTMLElement>('[data-icon]').forEach(i=>i.outerHTML=icon(i.dataset.icon!))
