// Write the frame's own identity into the PNG, as tEXt chunks.
// A manifest can drift from the frames and the frames still tell the truth, so the label lives
// in the bytes: a frame cannot be relabelled without editing the file. Same mechanism the
// release queue's render.mjs uses. A pack whose manifest named one commit while its frames came
// from another cost this programme two rounds, and this is the fix for that class.
// Usage: node label.mjs <png> key=value [key=value ...]
import { readFileSync, writeFileSync } from 'node:fs';
const [file, ...pairs] = process.argv.slice(2);
if (!file || pairs.length === 0) { console.error('usage: node label.mjs <png> key=value [...]'); process.exit(2); }
const buf = readFileSync(file);
const SIG = Buffer.from([0x89,0x50,0x4e,0x47,0x0d,0x0a,0x1a,0x0a]);
if (!buf.subarray(0,8).equals(SIG)) { console.error(`${file}: not a PNG`); process.exit(2); }
const T=(()=>{const t=new Int32Array(256);for(let n=0;n<256;n++){let c=n;for(let k=0;k<8;k++)c=c&1?0xedb88320^(c>>>1):c>>>1;t[n]=c;}return t;})();
const crc32=(b)=>{let c=-1;for(const x of b)c=T[(c^x)&0xff]^(c>>>8);return (c^-1)>>>0;};
const chunk=(type,data)=>{const len=Buffer.alloc(4);len.writeUInt32BE(data.length,0);const body=Buffer.concat([Buffer.from(type,'latin1'),data]);const crc=Buffer.alloc(4);crc.writeUInt32BE(crc32(body),0);return Buffer.concat([len,body,crc]);};
const parts=[];let off=8;
while(off<buf.length){const len=buf.readUInt32BE(off);const type=buf.subarray(off+4,off+8).toString('latin1');const end=off+12+len;if(type!=='tEXt')parts.push(buf.subarray(off,end));off=end;}
const labels=pairs.map((p)=>{const i=p.indexOf('=');return chunk('tEXt',Buffer.concat([Buffer.from(p.slice(0,i),'latin1'),Buffer.from([0]),Buffer.from(p.slice(i+1),'latin1')]));});
const ihdr=parts.shift();
writeFileSync(file,Buffer.concat([SIG,ihdr,...labels,...parts]));
console.log(`${file}: ${pairs.length} labels`);
