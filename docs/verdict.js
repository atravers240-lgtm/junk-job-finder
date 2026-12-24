// Decides Bid, Check first or No-Bid for one job and one company.
// Runs in the visitor's browser, so company details never leave it.
(function (root) {
'use strict';

const EXPERIENCE = {new: [0, 0], '1-2': [1, 2], '3-5': [3, 5], '5+': [5, 99]};
const CREW = {'1-2': 2, '3-5': 5, '6+': 0};
const PER_PERSON = 100000; // rule of thumb: contract dollars per crew member before size is worth a check
const SET_ASIDES = {'8A': '8(a)-certified', '8AN': '8(a)-certified', HZC: 'HUBZone-certified', HZS: 'HUBZone-certified',
  SDVOSBC: 'service-disabled veteran-owned', SDVOSBS: 'service-disabled veteran-owned', WOSB: 'women-owned',
  WOSBSS: 'women-owned', EDWOSB: 'economically disadvantaged women-owned', EDWOSBSS: 'economically disadvantaged women-owned'};
const money = n => n >= 1e6 ? `$${+(n / 1e6).toFixed(2)} million` : `$${n.toLocaleString('en-US')}`;

function judge(job, co = {}, now = new Date()) {
  const r = job.rules || {}, stops = [], checks = [], good = [], notes = [], ask = [];
  const read = job.packet === 'full';
  const add = (list, text, rule) => list.push(rule ? {text, quote: rule.quote, from: rule.from} : {text});

  // Size and equipment
  if (r.statewide) add(stops, 'It covers the whole state, which is too much ground for one small crew.');
  if (r.trash_route && co.truck !== 'packer') add(stops, 'It is a regular trash route. That takes garbage trucks and a crew on a fixed schedule.');
  if (r.big_equipment && co.truck !== 'rolloff') {
    // In a long packet a container can be one line of many. In the listing itself, it is the job.
    if (r.big_equipment.from === 'Listing') add(stops, 'It needs large trailers or containers, not box trucks.', r.big_equipment);
    else add(checks, 'The packet mentions large containers. See if you would have to supply them.', r.big_equipment);
  }
  const small = job.fit === 'Good match';
  if (small) add(good, 'The work described is junk removal.');
  else if (!stops.length) add(checks, 'The listing doesn’t say how much there is to haul.');
  if (r.value) {
    const crew = CREW[co.crew];
    if (crew && r.value.amount > crew * PER_PERSON) add(checks, `It is worth about ${money(r.value.amount)}, which is a lot of work for your crew.`, r.value);
    else add(notes, `Contract value: about ${money(r.value.amount)}.`, r.value);
  }

  // Experience
  const have = EXPERIENCE[co.exp];
  if (r.experience) {
    const need = r.experience.years;
    if (need && have && have[1] < need) add(stops, `It requires ${need} years of experience, and you don’t have that yet.`, r.experience);
    else if (need && have && have[0] >= need) add(good, `You meet the ${need}-year experience rule.`, r.experience);
    else if (need) add(checks, `It requires ${need} years of experience.`, r.experience);
    else if (!have) add(checks, 'It asks for experience in this kind of work.', r.experience);
    else if (have[0] < 3) {
      add(checks, have[0] ? 'It asks for experience, and yours is short.' : 'It asks for experience, and you’re new.', r.experience);
      ask.push('Is a new company able to qualify? Would references from smaller or private jobs count?');
    } else add(good, 'You have experience to show.', r.experience);
  }

  // Insurance
  const cover = {'1m': 1e6, '2m': 2e6}[co.cover], need = r.liability && r.liability.amount;
  if (co.cover === 'none') {
    add(checks, need ? `It requires ${money(need)} of liability insurance, and you have none yet. Get a quote before you bid.`
      : 'You have no liability insurance yet. Public buyers usually require it, so get a quote before you bid.', r.liability);
  } else if (need) {
    if (cover >= need) add(good, `Your insurance covers the ${money(need)} it requires.`, r.liability);
    else add(checks, `It requires ${money(need)} of liability insurance.${cover ? ' You would need to raise yours.' : ''}`, r.liability);
  } else if (r.liability) add(checks, 'It requires liability insurance, but the amount wasn’t clear.', r.liability);
  if (r.workers_comp && co.comp !== 'yes') add(checks, 'It requires workers’ compensation insurance.', r.workers_comp);
  if (r.auto) {
    if (co.truck === 'rented') add(checks, 'It requires vehicle insurance. Ask an insurer if a policy can cover rented trucks.', r.auto);
    else add(notes, 'It requires vehicle insurance.', r.auto);
  }
  if (co.truck === 'rented') {
    add(notes, 'Some truck rental contracts only allow personal moves. Make sure yours allows paid hauling.');
    ask.push('Can we use rented trucks, and what vehicle insurance would they need?');
  }

  // Money up front
  if (r.bond) {
    if (co.bond === 'no') add(stops, 'It requires a performance or payment bond, and you can’t get one.', r.bond);
    else if (co.bond === 'yes') add(good, 'You can get the bond it requires.', r.bond);
    else add(checks, 'It requires a performance or payment bond. Ask a bonding company if they would cover you.', r.bond);
  }
  if (r.bid_deposit) add(checks, 'You have to put down a deposit or bond with your bid.', r.bid_deposit);

  // Paperwork and dates
  if (r.visit) add(checks, 'There is a required visit or meeting. If you miss it, you can’t bid.', r.visit);
  if (r.permit) add(checks, 'It mentions a hauling permit or license. Ask if you need it before bidding.', r.permit);
  if (r.reuse) add(checks, 'You need a plan for reusing or donating items, such as a charity that will take them.', r.reuse);
  if (SET_ASIDES[job.set_aside]) add(checks, `Only ${SET_ASIDES[job.set_aside]} businesses can bid.`);
  else if (/^SB/.test(job.set_aside || '')) add(good, 'Only small businesses can bid.');
  else if (job.set_aside) add(checks, `Only some businesses can bid (federal code ${job.set_aside}).`);
  if (job.source === 'SAM.gov' && co.sam !== 'yes') add(checks, 'You must be registered on SAM.gov to win a federal job.');
  if (job.status !== 'Open for bids') add(checks, 'It isn’t open for bids yet.');
  if (job.due) {
    const days = Math.floor((new Date(job.due) - now) / 864e5);
    if (days < 5) add(checks, days < 1 ? 'Bids are due in less than a day.' : `Only ${days} full day${days === 1 ? '' : 's'} left to put a bid together.`);
  }
  if (r.prevailing_wage) add(notes, 'Prevailing wage applies. Workers must be paid at least the state’s set rate, so price your labor with it.', r.prevailing_wage);

  // What nobody has answered yet
  if (!stops.length && (!co.exp || !co.cover)) add(checks, 'Your company details aren’t filled in, so this only covers the job itself.');
  if (!read) {
    const missing = [];
    const need = (known, name, question) => { if (!known) { missing.push(name); ask.push(question); } };
    need(false, 'job size', 'How many pickups or loads do you expect, and how large are they?');
    need(r.liability && r.liability.amount, 'insurance amounts', 'What insurance types and amounts do you require?');
    need(r.bond || r.bid_deposit, 'bonds or deposits', 'Is a bid deposit, performance bond or payment bond required?');
    need(r.experience, 'experience rules', 'Is there a minimum amount of experience?');
    need(r.visit, 'site visits', 'Is there a required site visit or meeting?');
    if (!stops.length) add(checks, `The full bid packet wasn’t available to this page. Still unknown: ${missing.join(', ')}.`);
    ask.unshift('Could you send me the full bid packet, or tell me where to download it?');
  }

  const call = stops.length ? 'No-Bid' : checks.length ? 'Check first' : 'Bid';
  return {call, stops, checks, good, notes, questions: call === 'Check first' ? ask : []};
}

const FIELDS = {exp: Object.keys(EXPERIENCE), cover: ['none', '1m', '2m'], comp: ['yes', 'no'], bond: ['yes', 'no'],
  truck: ['rented', 'own', 'rolloff', 'packer'], crew: Object.keys(CREW), sam: ['yes', 'no']};
// Keep only known answers, since these can come from a link.
function cleanCompany(raw) {
  const co = {};
  for (const key in FIELDS) if (raw && FIELDS[key].includes(raw[key])) co[key] = raw[key];
  return co;
}

const api = {judge, cleanCompany};
if (typeof module !== 'undefined') module.exports = api; else root.verdict = api;
})(this);
