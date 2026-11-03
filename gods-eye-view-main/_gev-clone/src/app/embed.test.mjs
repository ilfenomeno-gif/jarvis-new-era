import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import {
  applyLayerChanges,
  applyView,
  getUiMode,
  installViews,
  isEmbedded,
  keepPanelRendering,
} from './embed.js';
import { createView } from '../view/index.js';

const fakeViewer = () => {
  const flights = [];
  return {
    flights,
    camera: {
      flyTo(options) {
        flights.push(options);
        options.complete();
      },
    },
  };
};
const fakeLayers = (enabled) => ({
  getAll: () =>
    ['flights', 'earthquakes', 'ais-live-vessels'].map((id) => ({
      id,
      enabled: enabled.has(id),
    })),
  isEnabled: (id) => enabled.has(id),
});
const recorder = (answers = {}) => {
  const calls = [];
  const run = async (name, args) => {
    calls.push([name, args]);
    const answer = answers[name];
    return typeof answer === 'function'
      ? answer(calls)
      : (answer ?? { ok: true });
  };
  return { calls, run };
};

test('embed mode is opt-in by query parameter', () => {
  assert.equal(isEmbedded({ search: '?embed=1' }), true);
  assert.equal(isEmbedded({ search: '?welcome=0' }), false);
});

test('UI mode defaults by context and rejects unknown query values', () => {
  assert.equal(getUiMode({ search: '?embed=1' }), 'globe');
  assert.equal(getUiMode({ search: '' }), 'full');
  assert.equal(getUiMode({ search: '?ui=panels' }), 'panels');
  assert.equal(getUiMode({ search: '?ui=full' }), 'full');
  assert.equal(getUiMode({ search: '?ui=unknown' }), 'globe');
});

test('panels UI keeps embed controls out while disabling clean view', async () => {
  const windowRef = new EventTarget();
  windowRef.parent = { postMessage() {} };
  windowRef.document = { body: { classList: new Set() } };
  windowRef.document.body.classList.add = function (...names) {
    for (const name of names) Set.prototype.add.call(this, name);
  };
  const shell = {
    initialRestorePromise: Promise.resolve(),
    clean: null,
    setCleanView(value) {
      this.clean = value;
    },
  };
  const remove = installViews({
    shell,
    viewer: fakeViewer(),
    dataManager: fakeLayers(new Set()),
    run: recorder().run,
    location: { search: '?embed=1&ui=panels', hash: '' },
    windowRef,
  });
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.equal(shell.clean, false);
  assert.equal(windowRef.document.body.classList.has('ui-embed'), true);
  assert.equal(windowRef.document.body.classList.has('ui-embed-panels'), true);
  remove();
});

test('short embed widths keep Data Layers and Context panels usable', () => {
  const styles = readFileSync(
    new URL('../ui/styles/embed.css', import.meta.url),
    'utf8',
  );
  assert.match(
    styles,
    /body\.ui-embed-panels #left-panel-stack > #data-panel,\s*body\.ui-embed-panels #left-panel-stack > #data-panel\.collapsed\s*\{\s*width: min\(280px, calc\(100vw - 32px\)\);/,
  );
  assert.match(
    styles,
    /body\.ui-embed-panels #right-context-rail\s*\{\s*width: min\(290px, calc\(100vw - 32px\)\);/,
  );
  assert.match(
    styles,
    /body\.ui-embed-panels #command-dock\s*\{\s*display: grid !important;\s*grid-template-areas: 'locations presets';\s*grid-template-columns: repeat\(2, minmax\(0, 1fr\)\);/,
  );
  assert.match(
    styles,
    /body\.ui-embed-panels #command-dock > #location-bar,\s*body\.ui-embed-panels #command-dock > #control-panel\s*\{\s*max-height: min\(42vh, 340px\);\s*overflow: visible;/,
  );
});

test('a view is applied through the app actions in order', async () => {
  const viewer = fakeViewer();
  const { calls, run } = recorder();
  const view = createView({
    camera: { lat: 25, lon: 121, altitude_m: 300000, pitch_deg: -40 },
    layers: ['ais-live-vessels'],
    style: 'thermal',
    map: 'osm',
    annotations: [{ type: 'pin', target: 'Taipei 101' }],
  });
  const steps = await applyView(view, {
    viewer,
    dataManager: fakeLayers(new Set(['earthquakes'])),
    run,
  });
  assert.deepEqual(
    calls.map(([name, args]) => [
      name,
      args.layerId ?? args.style ?? args.stack ?? null,
      args.enabled ?? null,
    ]),
    [
      ['set_visual_style', 'thermal', null],
      ['set_map_stack', 'osm', null],
      ['set_layer_visibility', 'earthquakes', false],
      ['set_layer_visibility', 'ais-live-vessels', true],
      ['stop_tracking', null, null],
      ['clear_annotations', null, null],
      ['annotate_map', null, null],
    ],
  );
  assert.equal(viewer.flights.length, 1);
  assert.ok(steps.every((step) => step.ok));
  assert.ok(steps.some((step) => step.step === 'camera'));
});

test('a batch layer change modifies only requested layers', async () => {
  const { calls, run } = recorder();
  const steps = await applyLayerChanges(
    ['satellites', 'flights', 'satellites'],
    true,
    { run },
  );

  assert.deepEqual(
    calls,
    [
      ['set_layer_visibility', { layerId: 'satellites', enabled: true }],
      ['set_layer_visibility', { layerId: 'flights', enabled: true }],
    ],
  );
  assert.equal(steps.length, 2);
  assert.ok(steps.every((step) => step.ok));
});

test('an embedded layer batch applies and reports the active layer snapshot', async () => {
  const posted = [];
  const parent = { postMessage: (message) => posted.push(message) };
  const windowRef = new EventTarget();
  windowRef.parent = parent;
  windowRef.document = { body: { classList: new Set() } };
  windowRef.document.body.classList.add = Set.prototype.add;
  const active = new Set(['cctv']);
  const dataManager = {
    ...fakeLayers(active),
    getAll: () =>
      ['cctv', 'satellites', 'flights'].map((id) => ({
        id,
        enabled: active.has(id),
      })),
  };
  const shell = {
    initialRestorePromise: Promise.resolve(),
    setCleanView() {},
  };
  const { calls, run } = recorder({
    set_layer_visibility: () => ({ ok: true }),
  });
  const action = async (_name, args) => {
    const result = await run('set_layer_visibility', args);
    if (result.ok) {
      if (args.enabled) active.add(args.layerId);
      else active.delete(args.layerId);
    }
    return result;
  };
  const remove = installViews({
    shell,
    viewer: fakeViewer(),
    dataManager,
    run: action,
    location: { search: '?embed=1&ui=panels', hash: '' },
    windowRef,
  });
  await new Promise((resolve) => setTimeout(resolve, 0));
  const event = new Event('message');
  Object.assign(event, {
    source: parent,
    origin: 'https://jarvis.example',
    data: {
      type: 'gev:layers',
      id: 'batch-1',
      layers: ['satellites', 'flights'],
      enabled: true,
    },
  });
  windowRef.dispatchEvent(event);
  await new Promise((resolve) => setTimeout(resolve, 0));

  assert.deepEqual(
    calls.map(([, args]) => args),
    [
      { layerId: 'satellites', enabled: true },
      { layerId: 'flights', enabled: true },
    ],
  );
  assert.deepEqual(posted.at(-1), {
    type: 'gev:layers-applied',
    id: 'batch-1',
    ok: true,
    steps: [
      {
        step: 'set_layer_visibility',
        layerId: 'satellites',
        ok: true,
      },
      {
        step: 'set_layer_visibility',
        layerId: 'flights',
        ok: true,
      },
    ],
    enabledLayers: ['cctv', 'satellites', 'flights'],
  });
  remove();
});

test('a followed entity is retried until its layer has it', async () => {
  let tries = 0;
  const { run } = recorder({
    track_entity: () => ({ ok: ++tries >= 3 }),
  });
  const view = createView({
    camera: { lat: 0, lon: 0 },
    follow: { kind: 'aircraft', id: 'abc123' },
  });
  const steps = await applyView(view, {
    viewer: fakeViewer(),
    dataManager: fakeLayers(new Set()),
    run,
    retryMs: 1,
  });
  assert.equal(tries, 3);
  assert.deepEqual(steps.at(-1), { step: 'follow', ok: true });
});

test('an embedded page takes views only from its parent and answers it', async () => {
  const posted = [];
  const targets = [];
  const parent = {
    postMessage: (message, target) => {
      posted.push(message);
      targets.push(target);
    },
  };
  const windowRef = new EventTarget();
  windowRef.parent = parent;
  windowRef.document = { body: { classList: new Set() } };
  windowRef.document.body.classList.add = Set.prototype.add;
  const shell = {
    initialRestorePromise: Promise.resolve(),
    clean: null,
    setCleanView(value) {
      this.clean = value;
    },
  };
  const { calls, run } = recorder();
  const remove = installViews({
    shell,
    viewer: fakeViewer(),
    dataManager: fakeLayers(new Set()),
    run,
    location: { search: '?embed=1', hash: '' },
    windowRef,
  });
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.equal(shell.clean, true);
  assert.deepEqual(posted, [{ type: 'gev:ready' }]);
  const send = (source, data, origin = 'https://host.example') => {
    const event = new Event('message');
    Object.assign(event, { source, data, origin });
    windowRef.dispatchEvent(event);
  };
  send({}, { type: 'gev:view', id: 1, view: { camera: { lat: 1, lon: 2 } } });
  send(parent, { type: 'gev:view', id: 2, view: { camera: {} } });
  send(parent, {
    type: 'gev:view',
    id: 3,
    view: { camera: { lat: 1, lon: 2 }, layers: ['flights'] },
  });
  await new Promise((resolve) => setTimeout(resolve, 10));
  assert.deepEqual(posted[1], {
    type: 'gev:view-applied',
    id: 2,
    ok: false,
    error: 'A view needs a camera lat and lon',
  });
  assert.equal(posted[2].id, 3);
  assert.equal(posted[2].ok, true);
  assert.ok(
    calls.some(
      ([name, args]) =>
        name === 'set_layer_visibility' && args.layerId === 'flights',
    ),
  );
  assert.equal(posted.filter((message) => message.id === 1).length, 0);
  // Ready names no data and goes to any parent; answers go only to the
  // origin that asked.
  assert.deepEqual(targets, [
    '*',
    'https://host.example',
    'https://host.example',
  ]);
  remove();
});

test('an app loaded inline into a panel page talks through its own window', async () => {
  const posted = [];
  const windowRef = new EventTarget();
  windowRef.parent = windowRef;
  windowRef.postMessage = (message) => posted.push(message);
  windowRef.document = { body: { classList: new Set() } };
  windowRef.document.body.classList.add = Set.prototype.add;
  Object.assign(windowRef, {
    requestAnimationFrame: () => 1,
    cancelAnimationFrame() {},
    setInterval: () => 1,
    clearInterval() {},
  });
  globalThis.GEV_EMBED_INLINE = true;
  try {
    assert.equal(isEmbedded({ search: '' }), true);
    const remove = installViews({
      shell: { initialRestorePromise: Promise.resolve() },
      viewer: fakeViewer(),
      dataManager: fakeLayers(new Set()),
      run: recorder().run,
      location: { search: '', hash: '' },
      windowRef,
    });
    await new Promise((resolve) => setTimeout(resolve, 0));
    assert.deepEqual(posted, [{ type: 'gev:ready' }]);
    const event = new Event('message');
    Object.assign(event, {
      source: windowRef,
      data: { type: 'gev:view', id: 7, view: { camera: { lat: 1, lon: 2 } } },
    });
    windowRef.dispatchEvent(event);
    await new Promise((resolve) => setTimeout(resolve, 10));
    assert.equal(posted[1].id, 7);
    assert.equal(posted[1].ok, true);
    remove();
  } finally {
    delete globalThis.GEV_EMBED_INLINE;
  }
});

test('historical map commands are applied and answered through the embed bridge', async () => {
  const posted = [];
  const windowRef = new EventTarget();
  windowRef.parent = {
    postMessage: (message) => posted.push(message),
  };
  windowRef.document = { body: { classList: new Set() } };
  windowRef.document.body.classList.add = Set.prototype.add;
  const historicalCommands = [];
  const remove = installViews({
    shell: { initialRestorePromise: Promise.resolve() },
    viewer: fakeViewer(),
    dataManager: fakeLayers(new Set()),
    run: recorder().run,
    historicalMap: {
      async execute(command) {
        historicalCommands.push(command);
        return { ok: true, year: 1938 };
      },
    },
    location: { search: '?embed=1', hash: '' },
    windowRef,
  });
  await new Promise((resolve) => setTimeout(resolve, 0));
  const event = new Event('message');
  Object.assign(event, {
    source: windowRef.parent,
    origin: 'https://host.example',
    data: {
      type: 'gev:historical-map',
      id: 'test-1',
      command: 'show',
      year: 1939,
    },
  });
  windowRef.dispatchEvent(event);
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.deepEqual(historicalCommands, [
    { type: 'gev:historical-map', command: 'show', year: 1939 },
  ]);
  assert.deepEqual(posted.at(-1), {
    type: 'gev:historical-map-applied',
    id: 'test-1',
    ok: true,
    result: { ok: true, year: 1938 },
  });
  remove();
});

test('annotations in a link are drawn after it restores, embedded or not', async () => {
  const { calls, run } = recorder();
  const an = encodeURIComponent(
    JSON.stringify([{ type: 'pin', target: 'Austin' }]),
  );
  installViews({
    shell: { initialRestorePromise: Promise.resolve() },
    viewer: fakeViewer(),
    dataManager: fakeLayers(new Set()),
    run,
    location: { search: '', hash: `#v=2&lat=1&lon=2&an=${an}` },
    windowRef: new EventTarget(),
  });
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.deepEqual(calls, [
    ['annotate_map', { annotations: [{ type: 'pin', target: 'Austin' }] }],
  ]);
});

test('a panel keeps drawing from a timer while animation frames stop', () => {
  let clock = 0;
  let tick = null;
  let frame = null;
  const windowRef = {
    requestAnimationFrame: (fn) => ((frame = fn), 1),
    cancelAnimationFrame: () => (frame = null),
    setInterval: (fn) => ((tick = fn), 1),
    clearInterval: () => (tick = null),
  };
  const drawn = [];
  const viewer = {
    resize: () => drawn.push('resize'),
    render: () => drawn.push('render'),
  };
  const stop = keepPanelRendering(viewer, { windowRef, now: () => clock });
  // Frames arrive: the render loop draws, so the timer does nothing.
  clock = 100;
  frame();
  tick();
  assert.deepEqual(drawn, []);
  // Frames stop, as in a panel its host reports hidden: the timer draws.
  clock = 400;
  tick();
  assert.deepEqual(drawn, ['resize', 'render']);
  stop();
  assert.equal(tick, null);
  assert.equal(frame, null);
});

test('a panel reports a render error in full and stops drawing', () => {
  let listener = null;
  let tick = null;
  const windowRef = {
    requestAnimationFrame: () => 1,
    cancelAnimationFrame() {},
    setInterval: (fn) => ((tick = fn), 1),
    clearInterval() {},
  };
  const drawn = [];
  const viewer = {
    resize() {},
    render: () => drawn.push('render'),
    scene: {
      renderError: {
        addEventListener: (fn) => ((listener = fn), () => (listener = null)),
      },
    },
  };
  const logged = [];
  const original = console.error;
  console.error = (...args) => logged.push(args.join(' '));
  try {
    let clock = 0;
    const stop = keepPanelRendering(viewer, { windowRef, now: () => clock });
    listener(viewer.scene, { name: 'RuntimeError', message: 'worker failed' });
    assert.match(logged[0], /render error: .*"message":"worker failed"/);
    clock = 1000;
    tick();
    assert.deepEqual(drawn, []);
    stop();
    assert.equal(listener, null);
  } finally {
    console.error = original;
  }
});

test('a followed aircraft owns the camera, and cockpit view is entered after it', async () => {
  const viewer = fakeViewer();
  const { calls, run } = recorder();
  const steps = await applyView(
    createView({
      camera: { lat: 32.7, lon: -117.2 },
      follow: { kind: 'military_aircraft', id: 'AE1234', cockpit: true },
    }),
    { viewer, dataManager: fakeLayers(new Set()), run, retryMs: 0 },
  );
  // Following worked at once, so no camera flight ended it.
  assert.equal(viewer.flights.length, 0);
  assert.deepEqual(calls.slice(-2), [
    ['track_entity', { query: 'ae1234', layerId: 'military' }],
    ['control_cockpit', { action: 'enter', targetLayer: 'military' }],
  ]);
  assert.ok(steps.every((step) => step.ok));
  assert.throws(
    () =>
      createView({
        camera: { lat: 0, lon: 0 },
        follow: { kind: 'satellite', id: '25544', cockpit: true },
      }),
    /no cockpit view/,
  );
});
