'use strict';

let windowsCamera = null;
const CAMERA_PROFILE_KEY = 'swift.camera.profile';
const BASIC_CAMERA_FIELDS = new Set(['exposure', 'gain', 'focus', 'white_balance']);
const cameraElement = name => document.getElementById(`native-camera-${name}`);

function cancelWindowsCamera() {
  windowsCamera?.controller.abort();
}

window.addEventListener('pagehide', cancelWindowsCamera);
document.addEventListener('keydown', event => {
  if (!windowsCamera || event.key !== 'Escape') return;
  event.preventDefault();
  cancelWindowsCamera();
});

function cameraFeedback(text, error = false) {
  const feedback = cameraElement('feedback');
  feedback.textContent = text;
  feedback.dataset.error = error;
}

function rememberedCameraProfile() {
  try {
    return localStorage.getItem(CAMERA_PROFILE_KEY);
  } catch {
    return null;
  }
}

function refreshProfilePicker(camera) {
  const name = cameraElement('profile').value;
  const profile = camera.tuning?.profiles.find(item => item.name === name);
  const source = {built_in: 'โปรไฟล์ตั้งต้น', saved: 'บันทึกบนเครื่องนี้', empty: 'ช่องว่าง'};
  cameraElement('profile-info').textContent = source[profile?.source] || '';
  cameraElement('load').disabled = !profile || profile.source === 'empty';
  cameraElement('remember').disabled = !profile || profile.source === 'empty';
  cameraElement('remember').checked = rememberedCameraProfile() === name;
}

function addCameraField(field) {
  const row = document.createElement('div');
  row.className = 'native-field';
  const header = document.createElement('div');
  header.className = 'native-field-header';
  const label = document.createElement('label');
  label.textContent = field.label;
  label.htmlFor = `native-camera-field-${field.key}`;
  const readback = document.createElement('output');
  readback.htmlFor = label.htmlFor;
  header.append(label, readback);

  const actions = document.createElement('div');
  actions.className = 'native-field-actions';
  const input = document.createElement('input');
  input.type = 'number';
  input.step = 'any';
  input.id = label.htmlFor;
  input.addEventListener('input', () => { input.dataset.dirty = 'true'; });

  function button(text, name, run) {
    const element = document.createElement('button');
    element.type = 'button';
    element.textContent = text;
    element.setAttribute('aria-label', `${name} ${field.label}`);
    element.addEventListener('click', run);
    return element;
  }

  function setValue(increment = 0) {
    if (input.value === '' || !Number.isFinite(input.valueAsNumber)) {
      cameraFeedback('กรุณากรอกค่าตัวเลข', true);
      input.focus();
      return;
    }
    tuneWindowsCamera('set', {key: field.key, value: input.valueAsNumber + increment});
  }
  input.addEventListener('keydown', event => {
    if (event.key !== 'Enter') return;
    event.preventDefault();
    setValue();
  });
  actions.append(button('−', 'ลด', () => setValue(-field.step)), input,
    button('+', 'เพิ่ม', () => setValue(field.step)), button('ใช้', 'ใช้ค่า', () => setValue()));

  let auto;
  if (field.has_auto) {
    auto = button('Auto', 'สลับ Auto', () => {
      tuneWindowsCamera('auto', {key: field.key, value: auto.getAttribute('aria-pressed') !== 'true'});
    });
    actions.append(auto);
  }
  row.append(header, actions);
  cameraElement(BASIC_CAMERA_FIELDS.has(field.key) ? 'basic' : 'advanced').append(row);
  return {input, readback, auto};
}

function renderCameraSettings(camera, tuning, action, fields) {
  const picker = cameraElement('profile');
  const profile = picker.value || tuning.loaded_profile || '1';
  picker.replaceChildren(...tuning.profiles.map(item =>
    new Option(item.source === 'empty' ? `${item.name} · ว่าง` : item.name, item.name)));
  picker.value = profile;
  camera.tuning = tuning;
  refreshProfilePicker(camera);

  const refreshAll = ['read', 'sync', 'load'].includes(action);
  for (const field of tuning.fields) {
    if (!camera.fields.has(field.key)) camera.fields.set(field.key, addCameraField(field));
    const {input, readback, auto} = camera.fields.get(field.key);
    const value = field.value === null ? '–' : field.value;
    const appliedHere = field.key === fields.key;
    const autoOn = field.auto === 1;
    readback.textContent = field.key === 'exposure' && autoOn ? 'Auto · ค่าจริงไม่ยืนยัน' : `กล้องรายงาน ${value}`;
    if (refreshAll || appliedHere || !input.dataset.dirty) {
      input.value = field.value ?? '';
      delete input.dataset.dirty;
    }
    if (auto) {
      auto.setAttribute('aria-pressed', field.auto === null ? 'mixed' : String(autoOn));
      auto.textContent = field.auto === null ? 'Auto ?' : autoOn ? 'Auto ✓' : 'Auto';
    }
  }
  if (refreshAll || action === 'video') {
    const resolution = cameraElement('resolution');
    resolution.replaceChildren(...tuning.resolutions.map(size => new Option(size.replace('x', ' × '), size)));
    resolution.value = tuning.resolution;
    cameraElement('fps').value = tuning.fps;
  }
  if (refreshAll || action === 'save') {
    cameraElement('flicker').value = tuning.anti_flicker;
    cameraElement('exposure-mode').value = tuning.exposure_mode;
  }
  cameraElement('old-tone').checked = tuning.old_tone;
  const {width, height, fps} = tuning.driver_video;
  cameraElement('output').textContent = width > 0 && height > 0
    ? `${width} × ${height}${fps > 0 ? ` · ${Number(fps.toFixed(1))} FPS` : ''}`
    : '';
  updateFinishedCameraRoi();
}

async function cameraResponseError(response, fallback) {
  const body = await response.json().catch(() => ({}));
  return new Error(body.error || (typeof body.detail === 'string' && body.detail) || fallback);
}

async function requestCameraTuning(camera, action, fields) {
  const response = await fetch(`${camera.url}/tuning?action=${action}`, {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(fields),
    signal: camera.controller.signal,
  });
  if (!response.ok) throw await cameraResponseError(response, 'ปรับกล้องไม่สำเร็จ');
  return response.json();
}

async function tuneWindowsCamera(action, fields = {}) {
  const camera = windowsCamera;
  if (!camera || camera.busy || camera.controller.signal.aborted) return;
  const tuningPanel = document.getElementById('native-tuning-fields');
  const snap = cameraElement('snap');
  camera.busy = true;
  tuningPanel.disabled = snap.disabled = true;
  cameraFeedback(action === 'read' ? 'กำลังอ่านค่ากล้อง…' : 'กำลังปรับค่ากล้อง…');
  try {
    let tuning = await requestCameraTuning(camera, action, fields);
    const remembered = rememberedCameraProfile();
    if (action === 'read' && tuning.profiles.some(profile => profile.name === remembered && profile.source !== 'empty')) {
      renderCameraSettings(camera, tuning, action, fields);
      cameraElement('profile').value = remembered;
      tuning = await requestCameraTuning(camera, 'load', {profile: remembered});
      action = 'load';
    }
    renderCameraSettings(camera, tuning, action, fields);
    cameraFeedback(action === 'read' ? '' : tuning.status, /rejected|could not|cannot|ปฏิเสธ/i.test(tuning.status));
  } catch (error) {
    if (!camera.controller.signal.aborted) cameraFeedback(error.message, true);
  } finally {
    camera.busy = false;
    if (!camera.controller.signal.aborted) {
      tuningPanel.disabled = !camera.tuning;
      snap.disabled = false;
    }
  }
}

cameraElement('profile').addEventListener('change', () => {
  if (windowsCamera) refreshProfilePicker(windowsCamera);
});
cameraElement('remember').addEventListener('change', event => {
  const selected = cameraElement('profile').value;
  try {
    if (event.target.checked) localStorage.setItem(CAMERA_PROFILE_KEY, selected);
    else if (rememberedCameraProfile() === selected) localStorage.removeItem(CAMERA_PROFILE_KEY);
  } catch {
    event.target.checked = false;
    cameraFeedback('เบราว์เซอร์บันทึกตัวเลือกโปรไฟล์ไม่ได้', true);
  }
});
cameraElement('sync').addEventListener('click', () => tuneWindowsCamera('sync'));
cameraElement('load').addEventListener('click', () => tuneWindowsCamera('load', {profile: cameraElement('profile').value}));
cameraElement('save').addEventListener('click', () => tuneWindowsCamera('save', {
  profile: cameraElement('profile').value,
  anti_flicker: cameraElement('flicker').value,
  exposure_mode: cameraElement('exposure-mode').value,
}));
cameraElement('video').addEventListener('click', () => {
  const fps = cameraElement('fps');
  if (!fps.reportValidity() || !fps.value) {
    cameraFeedback('กรุณาใส่ FPS ระหว่าง 1 ถึง 240', true);
    fps.focus();
    return;
  }
  tuneWindowsCamera('video', {resolution: cameraElement('resolution').value, fps: fps.valueAsNumber});
});
cameraElement('old-tone').addEventListener('change', event => tuneWindowsCamera('tone', {value: event.target.checked}));
cameraElement('driver').addEventListener('click', () => tuneWindowsCamera('driver'));
cameraElement('windows').addEventListener('click', () => sendWindowsCameraCommand('settings'));

async function sendWindowsCameraCommand(action) {
  const camera = windowsCamera;
  if (!camera || camera.controller.signal.aborted) return;
  const button = cameraElement(action === 'capture' ? 'snap' : 'windows');
  button.disabled = true;
  try {
    const response = await fetch(`${camera.url}/command?action=${action}`, {
      method: 'POST',
      signal: camera.controller.signal,
    });
    if (!response.ok) throw await cameraResponseError(response, 'ส่งคำสั่งไปยังกล้องไม่สำเร็จ');
    if (action === 'capture') {
      cameraFeedback('กำลังส่งภาพเข้า Swift…');
      return;
    }
  } catch (error) {
    if (!camera.controller.signal.aborted) cameraFeedback(error.message, true);
  }
  if (windowsCamera === camera) button.disabled = false;
}

function finishedRoiSize(width, height) {
  return ['width', 'height'].map((axis, index) => {
    const input = cameraElement(`roi-${axis}`);
    const requested = Math.trunc(input.valueAsNumber) || (index ? 850 : 900);
    return Math.min(Math.max(requested, 100), index ? height : width);
  });
}

function updateFinishedCameraRoi() {
  const camera = windowsCamera;
  const image = cameraElement('image');
  const box = cameraElement('roi');
  box.hidden = !camera || camera.fullFrame || image.hidden;
  if (box.hidden) return;
  const video = camera.tuning?.driver_video;
  const width = video?.width > 0 ? video.width : 1920;
  const height = video?.height > 0 ? video.height : 1080;
  const [cropWidth, cropHeight] = finishedRoiSize(width, height);
  const scale = Math.min(image.clientWidth / width, image.clientHeight / height);
  box.style.width = `${cropWidth * scale}px`;
  box.style.height = `${cropHeight * scale}px`;
  cameraElement('roi-label').textContent = `ROI ${cropWidth} × ${cropHeight}`;
}

cameraElement('roi-width').addEventListener('input', updateFinishedCameraRoi);
cameraElement('roi-height').addEventListener('input', updateFinishedCameraRoi);
cameraElement('image').addEventListener('load', updateFinishedCameraRoi);
window.addEventListener('resize', updateFinishedCameraRoi);

async function cropFinishedCameraPhoto(photo) {
  const image = await createImageBitmap(photo);
  try {
    const [width, height] = finishedRoiSize(image.width, image.height);
    const canvas = document.createElement('canvas');
    canvas.width = width;
    canvas.height = height;
    canvas.getContext('2d').drawImage(image,
      Math.floor((image.width - width) / 2), Math.floor((image.height - height) / 2),
      width, height, 0, 0, width, height);
    return await new Promise((resolve, reject) => {
      canvas.toBlob(blob => blob ? resolve(blob) : reject(new Error('ตัดภาพ ROI ไม่สำเร็จ')), 'image/jpeg', 0.95);
    });
  } finally {
    image.close();
  }
}

async function captureWithWindowsCamera(fullFrame = false) {
  if (!['127.0.0.1', 'localhost', '[::1]'].includes(window.location.hostname)) {
    throw new Error('เปิด http://127.0.0.1:8080/finished บนเครื่อง Windows ที่ต่อกล้อง เพื่อใช้แผงตั้งค่าและโปรไฟล์');
  }
  if (windowsCamera) return;

  const sessionId = crypto.randomUUID();
  const controller = new AbortController();
  const {signal} = controller;
  const camera = {controller, url: `/api/camera/${sessionId}`, fullFrame, fields: new Map(), busy: false};
  windowsCamera = camera;
  const opener = document.activeElement;
  const overlay = cameraElement('overlay');
  const image = cameraElement('image');
  const status = cameraElement('status');
  const live = cameraElement('live');
  cameraElement('profile').replaceChildren();
  cameraElement('basic').replaceChildren();
  cameraElement('advanced').replaceChildren();
  cameraElement('profile-info').textContent = '';
  cameraElement('output').textContent = '';
  const snap = cameraElement('snap');
  snap.textContent = fullFrame ? 'ถ่ายภาพ' : 'CAPTURE & ANALYZE';
  snap.disabled = document.getElementById('native-tuning-fields').disabled = true;
  cameraFeedback('');
  status.hidden = false;
  image.hidden = true;
  live.textContent = 'รอภาพจากกล้อง';
  live.dataset.live = 'false';
  cameraElement('roi-options').hidden = fullFrame;
  cameraElement('roi').hidden = true;
  overlay.classList.add('open');
  cameraElement('close').focus();

  let timer, previewUrl;
  async function refreshPreview() {
    try {
      const response = await fetch(`${camera.url}/preview`, {cache: 'no-store', signal});
      if (response.status === 200) {
        const photo = await response.blob();
        if (!signal.aborted) {
          const previousUrl = previewUrl;
          previewUrl = URL.createObjectURL(photo);
          image.src = previewUrl;
          if (previousUrl) URL.revokeObjectURL(previousUrl);
          if (image.hidden) {
            image.hidden = false;
            status.hidden = true;
            live.textContent = 'ภาพสด';
            live.dataset.live = 'true';
            requestAnimationFrame(updateFinishedCameraRoi);
            tuneWindowsCamera('read');
          }
        }
      }
    } catch {
      // Try the next frame while this camera session is open.
    } finally {
      if (!signal.aborted) timer = setTimeout(refreshPreview, 125);
    }
  }

  try {
    const capture = fetch(`/api/camera/capture?session_id=${sessionId}&full_frame=true`, {method: 'POST', signal});
    timer = setTimeout(refreshPreview, 125);
    const response = await capture;
    if (response.status === 404) {
      throw new Error('เปิดบริการกล้อง Windows ไม่ได้ กรุณาเปิดผ่าน run-local.cmd บนเครื่องที่ต่อกล้อง');
    }
    if (response.status === 204) return;
    if (!response.ok) throw await cameraResponseError(response, `Camera error (HTTP ${response.status})`);
    const photo = await response.blob();
    return fullFrame ? photo : await cropFinishedCameraPhoto(photo);
  } catch (error) {
    if (!signal.aborted) throw error;
  } finally {
    controller.abort();
    clearTimeout(timer);
    image.removeAttribute('src');
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    overlay.classList.remove('open');
    windowsCamera = null;
    opener?.focus();
  }
}
