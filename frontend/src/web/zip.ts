/** A ZIP of the original files (not compressed: photos already are). */
const TABLE = Uint32Array.from({ length: 256 }, (_, n) => {
  for (let k = 0; k < 8; k++) n = n & 1 ? 0xedb88320 ^ (n >>> 1) : n >>> 1;
  return n;
});

async function crc32(file: Blob) {
  let c = 0xffffffff;
  const reader = file.stream().getReader();
  for (let r = await reader.read(); !r.done; r = await reader.read()) {
    for (const b of r.value) c = TABLE[(c ^ b) & 255] ^ (c >>> 8);
  }
  return (c ^ 0xffffffff) >>> 0;
}

export async function zip(files: File[]) {
  const parts: BlobPart[] = [];
  const list: BlobPart[] = [];
  const used = new Set<string>();
  let [at, listSize] = [0, 0];
  for (const f of files) {
    const dot = f.name.lastIndexOf('.');
    const [base, ext] = dot > 0 ? [f.name.slice(0, dot), f.name.slice(dot)] : [f.name, ''];
    let name = f.name;
    for (let k = 1; used.has(name.toLowerCase()); k++) name = `${base}_${k}${ext}`;
    used.add(name.toLowerCase());
    const bytes = new TextEncoder().encode(name);
    const d = new Date(Math.max(f.lastModified, 315619200000));
    // version, UTF-8 names, not compressed, time, date, checksum, size twice, length of the name
    const common = new DataView(new ArrayBuffer(26));
    common.setUint16(0, 20, true);
    common.setUint16(2, 0x800, true);
    common.setUint16(6, (d.getHours() << 11) | (d.getMinutes() << 5) | (d.getSeconds() >> 1), true);
    common.setUint16(8, ((d.getFullYear() - 1980) << 9) | ((d.getMonth() + 1) << 5) | d.getDate(), true);
    common.setUint32(10, await crc32(f), true);
    common.setUint32(14, f.size, true);
    common.setUint32(18, f.size, true);
    common.setUint16(22, bytes.length, true);
    parts.push(new Uint8Array([0x50, 0x4b, 3, 4]), common, bytes, f);
    const tail = new DataView(new ArrayBuffer(14));
    tail.setUint32(10, at, true);
    list.push(new Uint8Array([0x50, 0x4b, 1, 2, 20, 0]), common, tail, bytes);
    at += 30 + bytes.length + f.size;
    listSize += 46 + bytes.length;
  }
  if (at + listSize > 0xfffffffe || files.length > 65534) throw new Error('This is too big for one download. Select fewer photos.');
  const end = new DataView(new ArrayBuffer(22));
  end.setUint32(0, 0x504b0506);
  end.setUint16(8, files.length, true);
  end.setUint16(10, files.length, true);
  end.setUint32(12, listSize, true);
  end.setUint32(16, at, true);
  return new Blob([...parts, ...list, end], { type: 'application/zip' });
}
