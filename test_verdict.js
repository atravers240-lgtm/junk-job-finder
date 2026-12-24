const test = require('node:test'), assert = require('node:assert');
const {judge, cleanCompany} = require('./docs/verdict.js');

const NOW = new Date('2026-12-23T17:00:00-05:00');
const rule = (extra = {}, from = 'Packet') => ({quote: 'words from the packet', from, ...extra});
const job = (more = {}) => ({title: 'Cleanout', fit: 'Good match', status: 'Open for bids', source: 'COMMBUYS',
  due: '2027-01-20T10:00:00-05:00', packet: 'full', rules: {}, set_aside: '', ...more});
const READY = {exp: '3-5', cover: '2m', comp: 'yes', bond: 'yes', truck: 'own', crew: '3-5', sam: 'yes'};
const NEW = {exp: 'new', cover: 'none', comp: 'no', truck: 'own', crew: '1-2', sam: 'no'};
const call = (j, co) => judge(j, co, NOW).call;
const texts = (list) => list.map(x => x.text).join(' ');

test('bid when the packet was read and every rule is met', () => {
  const rules = {liability: rule({amount: 1e6}), experience: rule({years: 3}), bond: rule(), workers_comp: rule(), prevailing_wage: rule()};
  const v = judge(job({rules}), READY, NOW);
  assert.equal(v.call, 'Bid');
  assert.match(texts(v.notes), /Prevailing wage/);
});
test('never bid when the packet was not read', () => {
  for (const packet of ['notice', 'none', undefined]) assert.equal(call(job({packet}), READY), 'Check first');
});
test('unread packet lists only what is still unknown', () => {
  const v = judge(job({packet: 'notice', rules: {experience: rule()}}), READY, NOW);
  assert.match(texts(v.checks), /insurance amounts/);
  assert.doesNotMatch(texts(v.checks), /experience rules/);
  assert.ok(v.questions.length >= 4);
});
test('no-bid on work a small crew cannot do', () => {
  for (const name of ['statewide', 'trash_route', 'big_equipment'])
    assert.equal(call(job({rules: {[name]: rule({}, 'Listing')}}), READY), 'No-Bid', name);
  assert.equal(call(job({rules: {trash_route: rule()}}), {...READY, truck: 'packer'}), 'Bid');
  assert.equal(call(job({rules: {big_equipment: rule({}, 'Listing')}}), {...READY, truck: 'rolloff'}), 'Bid');
});
test('containers mentioned deep in a packet are a check, not a stop', () => {
  assert.equal(call(job({rules: {big_equipment: rule()}}), READY), 'Check first');
});
test('years of experience', () => {
  const j = job({rules: {experience: rule({years: 5})}});
  assert.equal(call(j, {...READY, exp: 'new'}), 'No-Bid');
  assert.equal(call(j, {...READY, exp: '3-5'}), 'Check first');
  assert.equal(call(j, {...READY, exp: '5+'}), 'Bid');
  assert.equal(call(j, {...READY, exp: undefined}), 'Check first');
});
test('experience without a number is a question for a new company, not a stop', () => {
  const v = judge(job({rules: {experience: rule()}}), NEW, NOW);
  assert.equal(v.call, 'Check first');
  assert.match(texts(v.checks), /you’re new/);
});
test('insurance', () => {
  const j = job({rules: {liability: rule({amount: 2e6})}});
  assert.equal(call(j, READY), 'Bid');
  assert.match(texts(judge(j, {...READY, cover: '1m'}, NOW).checks), /\$2 million.*raise yours/);
  assert.match(texts(judge(j, {...READY, cover: 'none'}, NOW).checks), /have none yet/);
  assert.equal(call(job(), {...READY, cover: 'none'}), 'Check first');
});
test('rented trucks raise the vehicle insurance question', () => {
  const j = job({rules: {auto: rule()}});
  assert.equal(call(j, READY), 'Bid');
  assert.equal(call(j, {...READY, truck: 'rented'}), 'Check first');
});
test('bonds', () => {
  const j = job({rules: {bond: rule()}});
  assert.equal(call(j, {...READY, bond: 'no'}), 'No-Bid');
  assert.equal(call(j, {...READY, bond: undefined}), 'Check first');
});
test('value is weighed against crew size', () => {
  const j = job({rules: {value: rule({amount: 450000})}});
  assert.equal(call(j, READY), 'Bid');
  assert.equal(call(j, {...READY, crew: '1-2'}), 'Check first');
});
test('federal rules', () => {
  const j = job({source: 'SAM.gov', set_aside: 'SBA'});
  assert.equal(call(j, READY), 'Bid');
  assert.equal(call(j, {...READY, sam: 'no'}), 'Check first');
  assert.match(texts(judge({...j, set_aside: 'HZC'}, READY, NOW).checks), /HUBZone/);
  assert.equal(call({...j, set_aside: 'XYZ'}, READY), 'Check first');
});
test('close deadlines and unopened jobs', () => {
  assert.equal(call(job({due: '2026-12-25T10:00:00-05:00'}), READY), 'Check first');
  assert.equal(call(job({status: 'Coming soon'}), READY), 'Check first');
});
test('an unknown company never gets a bid on a job with rules', () => {
  for (const name of ['experience', 'liability', 'bond', 'workers_comp', 'bid_deposit'])
    assert.equal(call(job({rules: {[name]: rule()}}), {}), 'Check first', name);
});
test('a blank company never gets a bid', () => {
  assert.equal(call(job(), {}), 'Check first');
});
test('old data without rules still works', () => {
  assert.equal(call({title: 'x', fit: 'Worth a look', status: 'Open for bids', due: null}, {}), 'Check first');
});
test('answers from a link are checked', () => {
  assert.deepEqual(cleanCompany({exp: 'new', truck: '<img>', other: 'x', crew: 'constructor'}), {exp: 'new'});
  assert.deepEqual(cleanCompany(null), {});
});
