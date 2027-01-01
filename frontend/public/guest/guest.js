'use strict';
// The guest's page. It only talks to the photographer's computer, and keeps nothing on the phone:
// the selfie goes to /api/selfie, then the photos are shown thanks to a cookie that this script can't read.

const TEXT = {
  en: { title: 'Find your photos', intro: 'Take a selfie to see the photos you are in.',
    p1: 'Your selfie goes to the photographer’s computer, only to find your photos. It is not saved.',
    p2: 'You only see the photos where your face is recognized. Other people may be in them too.',
    p4: 'The photographer sees which photos were found for you, but not your selfie.',
    p3: 'Take a selfie of yourself only, not of someone else.',
    agree: 'I agree, open the camera', look: 'Look at the camera, in good light, alone in the picture.', shoot: 'Take the selfie', cancel: 'Cancel',
    wait: 'Looking for your photos…', more: 'New photos appear here by themselves during the event.', again: 'Take another selfie',
    leave: 'Finish and erase my face data', save: 'Save the photo', close: 'Close', prev: 'Previous photo', next: 'Next photo', retry: 'Try again',
    n0: 'No photos of you yet', n1: '1 photo of you', n: '{n} photos of you', bye: 'Done. Your face data is erased.',
    noface: 'No face was found. Try again in better light.', small: 'Come closer to the camera.', many: 'Only one person can be in the selfie.',
    picture: 'This picture can’t be read. Try again.', busy: 'Many people are searching. Try again in a minute.',
    session: 'Take a new selfie to see your photos.', key: 'This link is no longer valid. Scan the QR code again.',
    closed: 'This event is closed.', offline: 'The photographer’s computer can’t be reached. Try again later.' },
  fr: { title: 'Trouvez vos photos', intro: 'Prenez un selfie pour voir les photos où vous êtes.',
    p1: 'Votre selfie va sur l’ordinateur du photographe, seulement pour trouver vos photos. Il n’est pas enregistré.',
    p2: 'Vous voyez seulement les photos où votre visage est reconnu. D’autres personnes peuvent aussi y être.',
    p4: 'Le photographe voit quelles photos ont été trouvées pour vous, mais pas votre selfie.',
    p3: 'Prenez un selfie de vous uniquement, pas de quelqu’un d’autre.',
    agree: 'J’accepte, ouvrir l’appareil photo', look: 'Regardez l’objectif, avec une bonne lumière, sans personne d’autre.', shoot: 'Prendre le selfie', cancel: 'Annuler',
    wait: 'Recherche de vos photos…', more: 'Les nouvelles photos apparaissent ici toutes seules pendant l’événement.', again: 'Prendre un autre selfie',
    leave: 'Terminer et effacer les données de mon visage', save: 'Enregistrer la photo', close: 'Fermer', prev: 'Photo précédente', next: 'Photo suivante', retry: 'Réessayer',
    n0: 'Pas encore de photo de vous', n1: '1 photo de vous', n: '{n} photos de vous', bye: 'C’est fait. Les données de votre visage sont effacées.',
    noface: 'Aucun visage trouvé. Réessayez avec plus de lumière.', small: 'Approchez-vous de l’appareil.', many: 'Une seule personne doit être sur le selfie.',
    picture: 'Cette image est illisible. Réessayez.', busy: 'Beaucoup de personnes cherchent en ce moment. Réessayez dans une minute.',
    session: 'Prenez un nouveau selfie pour voir vos photos.', key: 'Ce lien n’est plus valable. Scannez à nouveau le QR code.',
    closed: 'Cet événement est fermé.', offline: 'L’ordinateur du photographe est injoignable. Réessayez plus tard.' },
  ar: { title: 'اعثر على صورك', intro: 'التقط صورة سيلفي لرؤية الصور التي تظهر فيها.',
    p1: 'تُرسل صورة السيلفي إلى حاسوب المصوّر فقط للعثور على صورك، ولا يتم حفظها.',
    p2: 'ترى فقط الصور التي يتم التعرف فيها على وجهك. قد يظهر فيها أشخاص آخرون أيضًا.',
    p4: 'يرى المصوّر الصور التي عُثر عليها لك، لكنه لا يرى صورة السيلفي.',
    p3: 'التقط صورة لنفسك فقط، وليس لشخص آخر.',
    agree: 'أوافق، افتح الكاميرا', look: 'انظر إلى الكاميرا في إضاءة جيدة، وحدك في الصورة.', shoot: 'التقط الصورة', cancel: 'إلغاء',
    wait: 'جارٍ البحث عن صورك…', more: 'تظهر الصور الجديدة هنا تلقائيًا أثناء الحدث.', again: 'التقط صورة سيلفي أخرى',
    leave: 'إنهاء ومسح بيانات وجهي', save: 'حفظ الصورة', close: 'إغلاق', prev: 'الصورة السابقة', next: 'الصورة التالية', retry: 'حاول مجددًا',
    n0: 'لا توجد صور لك بعد', n1: 'صورة واحدة لك', n: 'عدد صورك: {n}', bye: 'تم. مُسحت بيانات وجهك.',
    noface: 'لم يتم العثور على وجه. حاول مجددًا في إضاءة أفضل.', small: 'اقترب من الكاميرا.', many: 'يجب أن يكون شخص واحد فقط في الصورة.',
    picture: 'تعذّرت قراءة الصورة. حاول مجددًا.', busy: 'يبحث الكثيرون الآن. حاول مجددًا بعد دقيقة.',
    session: 'التقط صورة سيلفي جديدة لرؤية صورك.', key: 'لم يعد هذا الرابط صالحًا. امسح رمز QR مجددًا.',
    closed: 'هذا الحدث مغلق.', offline: 'تعذّر الوصول إلى حاسوب المصوّر. حاول لاحقًا.' },
};

const $ = (id) => document.getElementById(id);
const video = document.querySelector('video');
const big = document.querySelector('#viewer > img');
const key = location.hash.slice(1);          // the part after # is never sent by the browser: only api() sends it
let lang = ['fr', 'ar'].find((l) => navigator.language.startsWith(l)) || 'en';
let list = [], at = 0, shown = '', stream = null, message = '';
const t = (k) => TEXT[lang][k] || TEXT[lang].offline;

function translate() {
  document.documentElement.lang = lang;
  document.documentElement.dir = lang === 'ar' ? 'rtl' : 'ltr';
  document.querySelectorAll('[data-t]').forEach((e) => { e.textContent = t(e.dataset.t); });
  document.querySelectorAll('[data-label]').forEach((e) => { e.setAttribute('aria-label', t(e.dataset.label)); });
  document.querySelectorAll('#langs button').forEach((b) => b.setAttribute('aria-pressed', b.lang === lang));
  $('count').textContent = (t(list.length > 1 ? 'n' : 'n' + list.length)).replace('{n}', list.length);
  if (message) $('text').textContent = t(message);
}
function show(id) {
  shown = id;
  for (const s of document.querySelectorAll('section')) s.hidden = s.id !== id;
  if (id !== 'camera' && stream) {
    stream.getTracks().forEach((x) => x.stop());
    stream = null;
  }
}
function say(code) {
  message = code;
  $('retry').hidden = code === 'key' || code === 'closed';
  $('viewer').hidden = true;
  show('message');
  translate();
}
async function api(path, body) {
  let r;
  try {
    r = await fetch(path, { method: body === undefined ? 'GET' : 'POST', body, headers: { 'X-Event': key }, credentials: 'same-origin', cache: 'no-store' });
  } catch {
    throw new Error('offline');
  }
  const d = await r.json().catch(() => ({ error: 'offline' }));
  if (!r.ok) throw new Error(d.error);
  return d;
}

function showPhotos(photos) {
  const known = new Set(list.map((p) => p.id)), now = new Set(photos.map((p) => p.id));
  const same = known.size === now.size && photos.every((p) => known.has(p.id));
  const current = list[at] && list[at].id;
  list = photos;
  at = Math.max(0, list.findIndex((p) => p.id === current));
  if (!same || !$('grid').childElementCount) {
    $('grid').replaceChildren(...photos.map((p) => {
      const b = document.createElement('button'), im = document.createElement('img');
      im.src = `/photo/${p.id}/thumb`;
      im.loading = 'lazy';
      im.alt = '';
      b.append(im);
      b.onclick = () => open(list.findIndex((x) => x.id === p.id));
      return b;
    }));
  }
  if (!now.has(current)) $('viewer').hidden = true;
  show('photos');
  translate();
}
function open(i) {
  if (!list.length) return;
  at = (i + list.length) % list.length;
  big.src = `/photo/${list[at].id}/full`;
  $('save').href = `/photo/${list[at].id}/full?save`;
  $('viewer').hidden = false;
}

async function send(source, w, h) {
  const k = Math.min(1, 800 / Math.max(w, h)), c = document.createElement('canvas');
  c.width = w * k;
  c.height = h * k;
  c.getContext('2d').drawImage(source, 0, 0, c.width, c.height);
  show('wait');
  try {
    const blob = await new Promise((ok) => c.toBlob(ok, 'image/jpeg', 0.88));
    list = [];
    $('grid').replaceChildren();
    showPhotos((await api('/api/selfie', blob)).photos);
  } catch (e) {
    say(e.message);
  }
}
async function camera() {
  try {
    stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'user', width: { ideal: 1280 } } });
    video.srcObject = stream;
    show('camera');
    await video.play();
  } catch {                                  // some apps that scan QR codes don't give the camera to pages
    show('start');
    $('file').click();
  }
}

$('agree').onclick = $('again').onclick = camera;
$('retry').onclick = () => (message === 'offline' ? begin() : show('start'));
$('cancel').onclick = () => show('start');
$('shoot').onclick = () => video.videoWidth && send(video, video.videoWidth, video.videoHeight);
$('file').onchange = async () => {
  const f = $('file').files[0];
  $('file').value = '';
  if (!f) return;
  try {
    const im = await createImageBitmap(f);
    await send(im, im.width, im.height);
  } catch {
    say('picture');
  }
};
$('leave').onclick = async () => {
  try {
    await api('/api/leave', '');
    list = [];
    $('grid').replaceChildren();
    say('bye');
  } catch (e) {
    say(e.message);
  }
};
$('close').onclick = () => { $('viewer').hidden = true; big.removeAttribute('src'); };
$('prev').onclick = () => open(at - 1);
$('next').onclick = () => open(at + 1);
document.onkeydown = (e) => {
  if ($('viewer').hidden) return;
  if (e.key === 'Escape') $('close').click();
  if (e.key === 'ArrowLeft') open(at - 1);
  if (e.key === 'ArrowRight') open(at + 1);
};
document.querySelectorAll('#langs button').forEach((b) => { b.onclick = () => { lang = b.lang; translate(); }; });
window.onhashchange = () => location.reload();
setInterval(async () => {                    // new photos of the event
  if (shown !== 'photos' || document.hidden) return;
  try {
    const { photos } = await api('/api/photos');
    if (shown === 'photos') showPhotos(photos);
  } catch (e) {
    if (e.message !== 'offline' && shown === 'photos') say(e.message);
  }
}, 30000);

async function begin() {
  show('wait');
  try {
    const e = await api('/api/event');
    $('name').textContent = document.title = e.name;
  } catch (e) {
    return say(e.message);
  }
  try {
    showPhotos((await api('/api/photos')).photos);      // the page was reloaded
  } catch {
    show('start');
  }
}
translate();
begin();
