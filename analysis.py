"""
Face Search analysis on top of engine.py: matching one or several people, grouping all the
faces of a folder by person, finding duplicate photos, and exporting an album (ZIP / PDF).
"""
import io
import os
import random
import hashlib
import itertools
import zipfile

import numpy as np

import engine as E

HIT_MIN = 0.25              # video moments below this are never sent (lowest value of the UI slider)
MORE_REFS = 0.02            # with more photos of the person, strangers match more often by chance: ask a bit more
REJECTED = 0.50             # a face this close to someone the user said "no" to is that other person
EDGE = 0.52                 # two faces this similar are linked when grouping people
ASK, ASK_ONE = 0.44, 0.47   # below that, no question "same person?" (ASK_ONE: when both are single photos)
MERGE = 0.60                # two groups whose average faces are this similar become one
MIN_FACE = 0.018            # ignore tiny background faces when grouping (fraction of the photo width)
LOOK_BITS = 14              # photos whose 256-bit hashes differ by at most this look the same


# ----------------------------------------------------------------- matching
def _assign(sims):
    """sims[person, face] -> (score, [face per person]). Every person needs a different face;
    the score is that of the least certain person."""
    k, n = sims.shape
    if n < k:
        return 0.0, None
    if k == 1:
        i = int(np.argmax(sims[0]))
        return float(sims[0, i]), [i]
    top = [np.argsort(-sims[g])[:k] for g in range(k)]
    best = (-1.0, None)
    for combo in itertools.product(*top):
        if len(set(combo)) == k:
            sc = float(min(sims[g, f] for g, f in enumerate(combo)))
            if sc > best[0]:
                best = (sc, [int(f) for f in combo])
    return best


def likeness(embs, refs):
    """How much each face looks like the person of these reference faces."""
    return (embs @ refs.T).max(axis=1) - MORE_REFS * float(np.log2(len(refs)))


def match(entry, wanted, unwanted, rejected=None):
    """Compare a photo/video with people. wanted / unwanted: lists of [n, 128] arrays (one per person).
    rejected: for each wanted person, the faces the user said are someone else (or None).
    Returns None, or {score, boxes, avoid, t, hits}."""
    if not len(entry.embs):
        return None
    sims = np.stack([likeness(entry.embs, w) for w in wanted])
    for i, no in enumerate(rejected or []):
        if no is not None and len(no):
            other = (entry.embs @ no.T).max(axis=1)
            sims[i, (other >= REJECTED) & (other > sims[i])] = 0
    out = {"t": None, "hits": None}
    if len(entry.times):                                  # video: everyone must be there at the same moment
        best, hits = (-1.0, None, 0.0), []
        for t in np.unique(entry.times):
            idx = np.nonzero(entry.times == t)[0]
            sc, faces = _assign(sims[:, idx])
            if faces is None:
                continue
            if sc >= HIT_MIN:
                hits.append([round(float(t), 1), round(sc, 3)])
            if sc > best[0]:
                best = (sc, [int(idx[f]) for f in faces], float(t))
        score, faces, t = best
        out.update(t=round(t, 2), hits=hits)
    else:
        score, faces = _assign(sims)
    if faces is None:
        return None
    out["score"] = score
    out["boxes"] = [[round(float(v), 4) for v in entry.boxes[f]] for f in faces]
    out["avoid"] = max((float(likeness(entry.embs, u).max()) for u in unwanted), default=0.0)
    return out


# ----------------------------------------------------------------- grouping faces by person
def cluster(embs, stop=None, progress=None):
    """Group face embeddings by person ("Chinese whispers" on a nearest-neighbour graph).
    Returns lists of indices, biggest first."""
    n = len(embs)
    if not n:
        return []
    k = min(24, n)
    nbrs = []
    block = 1024
    for a in range(0, n, block):
        if stop is not None and stop.is_set():
            return []
        s = embs[a:a + block] @ embs.T
        s[np.arange(len(s)), np.arange(a, a + len(s))] = -1
        top = np.argpartition(-s, k - 1, axis=1)[:, :k]
        val = np.take_along_axis(s, top, axis=1)
        for row, v in zip(top, val):
            keep = v >= EDGE
            nbrs.append(list(zip(row[keep].tolist(), v[keep].tolist())))
        if progress:
            progress(min(n, a + block) / n)
    links = [dict(x) for x in nbrs]                        # make links go both ways
    for i, x in enumerate(nbrs):
        for j, v in x:
            links[j][i] = v
    label = list(range(n))
    order = [i for i in range(n) if links[i]]
    rnd = random.Random(1)
    for _ in range(20):
        rnd.shuffle(order)
        changed = 0
        for i in order:
            votes = {}
            for j, v in links[i].items():
                votes[label[j]] = votes.get(label[j], 0.0) + v
            new = max(votes, key=lambda x: (votes[x], -x))
            if new != label[i]:
                label[i] = new
                changed += 1
        if not changed:
            break
    groups = {}
    for i, l in enumerate(label):
        groups.setdefault(l, []).append(i)
    groups = sorted((g for g in groups.values() if len(g) > 1), key=len, reverse=True)

    merged, cents = [], []                                 # join groups that are clearly the same person
    for g in groups:
        total = embs[g].sum(axis=0)
        c = total / (np.linalg.norm(total) + 1e-9)
        if cents:
            s = np.stack(cents) @ c
            i = int(np.argmax(s))
            if s[i] >= MERGE:
                merged[i] = merged[i] + g
                total = embs[merged[i]].sum(axis=0)
                cents[i] = total / (np.linalg.norm(total) + 1e-9)
                continue
        merged.append(g)
        cents.append(c)
    return sorted(merged, key=len, reverse=True)


def doubts(centers, sizes, stop=None, most=3000):
    """Pairs of groups that may be the same person: [(likeness, i, j)], most alike first.
    centers: average face of each group; sizes: number of faces (1 = seen only once)."""
    n, single, out = len(centers), np.asarray(sizes) < 2, []
    for a in range(0, n, 1024):
        if stop is not None and stop.is_set():
            break
        s = centers[a:a + 1024] @ centers.T
        i, j = np.nonzero(s >= ASK)
        v = s[i, j]
        i += a
        ok = (i < j) & ((v >= ASK_ONE) | ~(single[i] & single[j]))
        out += zip(v[ok].tolist(), i[ok].tolist(), j[ok].tolist())
        if len(out) > 4 * most:
            out = sorted(out, reverse=True)[:most]
    return sorted(out, reverse=True)[:most]


# ----------------------------------------------------------------- duplicates
def _sha1(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.digest()


def _popcount(a):
    if hasattr(np, "bitwise_count"):
        return np.bitwise_count(a)
    return np.array([bin(i).count("1") for i in range(256)], np.uint8)[a]


def duplicates(files, stop=None, progress=None):
    """files: [(path, Entry)]. Returns [(kind, [index...])] with kind "exact" (same bytes)
    or "similar" (resized, recompressed, re-sent by WhatsApp...). The best copy comes first."""
    def quality(i):
        e = files[i][1]
        return (-(e.w * e.h), -(e.sig[0] if e.sig else 0), len(files[i][0]))

    by_size, same_as, exact = {}, {}, {}
    for i, (_, e) in enumerate(files):
        by_size.setdefault(e.sig[0], []).append(i)
    todo = [g for g in by_size.values() if len(g) > 1]
    for n, g in enumerate(todo):
        if stop is not None and stop.is_set():
            return []
        seen = {}
        for i in g:
            try:
                seen.setdefault(_sha1(files[i][0]), []).append(i)
            except OSError:
                pass
        for same in seen.values():
            if len(same) > 1:
                same.sort(key=quality)
                exact[same[0]] = same
                for i in same[1:]:
                    same_as[i] = same[0]
        if progress:
            progress(0.5 * (n + 1) / len(todo))

    idx = [i for i, (_, e) in enumerate(files) if e.hash and i not in same_as and e.w and e.h]
    idx.sort(key=quality)
    groups, taken = [], np.zeros(len(idx), bool)
    if idx:
        h = np.frombuffer(bytes.fromhex("".join(files[i][1].hash for i in idx)), np.uint8).reshape(len(idx), 32)
        if hasattr(np, "bitwise_count"):
            h = h.copy().view(np.uint64)
        ratio = np.array([files[i][1].w / files[i][1].h for i in idx])
        for a in range(len(idx)):                          # each group is built around its best photo
            if a % 500 == 0:
                if stop is not None and stop.is_set():
                    return []
                if progress:
                    progress(0.5 + 0.5 * a / len(idx))
            if taken[a]:
                continue
            near = _popcount(h[a + 1:] ^ h[a]).sum(axis=1) <= LOOK_BITS
            near &= ~taken[a + 1:] & (np.abs(ratio[a + 1:] / ratio[a] - 1) < 0.03)
            hit = np.nonzero(near)[0] + a + 1
            if len(hit):
                taken[hit] = True
                members = []
                for i in [idx[a]] + [idx[j] for j in hit]:
                    members += exact.pop(i, [i])
                groups.append(("similar", sorted(members, key=quality)))
    groups += [("exact", g) for g in exact.values()]

    def wasted(g):
        return sum(files[i][1].sig[0] for i in g[1][1:])
    return sorted(groups, key=lambda g: (g[0] != "exact", -wasted(g)))


# ----------------------------------------------------------------- album export
def export_zip(paths, target):
    """Original files in a ZIP. Returns how many were added."""
    n, used = 0, set()
    with zipfile.ZipFile(target, "w", zipfile.ZIP_STORED, allowZip64=True, strict_timestamps=False) as z:
        for p in paths:
            base, ext = os.path.splitext(os.path.basename(p))
            name, k = base + ext, 1
            while name.lower() in used:
                name, k = f"{base}_{k}{ext}", k + 1
            try:
                with open(p, "rb"):                        # unreadable file: skip it, keep the ZIP valid
                    pass
                z.write(p, name)
            except OSError:
                continue
            used.add(name.lower())
            n += 1
    return n


def export_pdf(paths, target):
    """One photo per A4 page (portrait or landscape). Written page by page, so big albums are fine."""
    offsets, kids, n = {}, [], 0
    with open(target, "wb") as f:
        def obj(num, body, stream=None):
            offsets[num] = f.tell()
            f.write(b"%d 0 obj\n" % num + body)
            if stream is not None:
                f.write(b"\nstream\n" + stream + b"\nendstream")
            f.write(b"\nendobj\n")

        f.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        num = 3
        for p in paths:
            if E.is_video(p):
                continue
            try:
                im = E.open_image(p, 2000)
            except Exception:
                continue
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=88)
            w, h = im.size
            pw, ph = (842, 595) if w > h else (595, 842)
            k = min((pw - 48) / w, (ph - 48) / h)
            dw, dh = w * k, h * k
            draw = b"q %.2f 0 0 %.2f %.2f %.2f cm /I Do Q" % (dw, dh, (pw - dw) / 2, (ph - dh) / 2)
            obj(num, b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceRGB "
                     b"/BitsPerComponent 8 /Filter /DCTDecode /Length %d >>" % (w, h, len(buf.getvalue())), buf.getvalue())
            obj(num + 1, b"<< /Length %d >>" % len(draw), draw)
            obj(num + 2, b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %d %d] /Contents %d 0 R "
                         b"/Resources << /XObject << /I %d 0 R >> >> >>" % (pw, ph, num + 1, num))
            kids.append(num + 2)
            num += 3
            n += 1
        obj(1, b"<< /Type /Catalog /Pages 2 0 R >>")
        obj(2, b"<< /Type /Pages /Count %d /Kids [%s] >>" % (n, b" ".join(b"%d 0 R" % k for k in kids)))
        xref = f.tell()
        f.write(b"xref\n0 %d\n0000000000 65535 f \n" % num)
        for i in range(1, num):
            f.write(b"%010d 00000 n \n" % offsets[i])
        f.write(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (num, xref))
    return n
