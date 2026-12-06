const assert = require('node:assert/strict');
const fs = require('node:fs');
const { resolve } = require('node:path');

const [step, ...args] = process.argv.slice(2);
const stateFile = '.build-steps';
const state = fs.existsSync(stateFile) ? fs.readFileSync(stateFile, 'utf8') : '';

if (step === 'test') {
  assert.equal(process.versions.node.split('.')[0], '24');
  assert.equal(args.at(-1), '--watch=false');
  assert.equal(state, '');
} else {
  const scripts = require(resolve('package.json')).scripts;
  const order = ['test', 'lint', 'format:check', 'e2e', 'build'].filter(name => name in scripts);
  assert.equal(step, order[state.split('\n').filter(Boolean).length]);
}
fs.appendFileSync(stateFile, step + '\n');
