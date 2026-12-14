const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const Module = require('node:module');
const ts = require('typescript');
const React = require('react');
const { renderToStaticMarkup } = require('react-dom/server');
const root = path.resolve(__dirname, '..');

function load(relative, aliases = {}) {
  const filename = path.join(root, relative);
  const mod = new Module(filename, module);
  mod.filename = filename;
  mod.paths = Module._nodeModulePaths(path.dirname(filename));
  const original = mod.require.bind(mod);
  mod.require = name => Object.hasOwn(aliases, name) ? aliases[name] : original(name);
  mod._compile(ts.transpileModule(fs.readFileSync(filename, 'utf8'), {
    compilerOptions: {module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2020},
  }).outputText, filename);
  return mod.exports;
}

const utils = load('lib/utils.ts');
const { Timeline } = load('components/Timeline.tsx', {'@/lib/utils': utils});
const { experimentCsv } = load('lib/experiments.ts');
const render = (event, data) => renderToStaticMarkup(React.createElement(Timeline, {
  events: [{id: 1, event, data, timestamp: '2026-12-09T00:00:00Z'}],
}));

test('structured retry feedback renders without crashing', () => {
  const html = render('retry', {attempt: 1, feedback: {failed: 2, meaningful_pass: false}});
  assert.match(html, /failed/);
  assert.match(html, /Retrying/);
});
test('failed tools display their actual name and failure', () => {
  const html = render('tool_finished', {name: 'read_file', ok: false});
  assert.match(html, /read_file/);
  assert.match(html, /Failed/);
  assert.match(html, /text-red-500/);
});
test('patch status comes from backend ok boolean', () => {
  assert.match(render('patch_applied', {ok: true}), />applied</);
  assert.match(render('patch_applied', {ok: false}), />rejected</);
});
test('missing or invalid event dates are displayed honestly', () => {
  assert.equal(utils.formatDate(undefined), 'Unavailable');
  assert.equal(utils.formatDate('invalid'), 'Unavailable');
  assert.notEqual(utils.formatDate('2026-12-09T00:00:00Z'), 'Invalid Date');
});
test('CSV uses supplied measured rows and preserves zero measurements', () => {
  const csv = experimentCsv([{variant: 'D', total_tasks: 1, resolved: 0, mean_tokens: 0}]);
  assert.match(csv, /"D","1","0"/);
  assert.match(csv, /,"0",/);
  assert.equal(csv.split('\r\n').length, 2);
});

test('naive backend UTC dates match explicit UTC event timestamps', () => {
  assert.equal(utils.formatDate('2026-12-09T04:34:09'), utils.formatDate('2026-12-09T04:34:09Z'));
});


const {JobMetrics} = load('components/JobMetrics.tsx', {'@/lib/utils': utils});
test('repair metrics show measured zero and unknown separately, with actual cloud status', () => {
  const html = renderToStaticMarkup(React.createElement(JobMetrics,{data:{metrics:{attempts:0,total_tokens:42},source:'recorded_report',export_status:'failed',run_id:'abc',run_url:'https://workspace.example/run'}}));
  assert.match(html,/Reported total tokens/); assert.match(html,/>42</);
  assert.match(html,/>0</); assert.match(html,/Unavailable/);
  assert.match(html,/Cloud export: failed/); assert.match(html,/Databricks MLflow/);
});
