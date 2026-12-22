// Validate source without evaluating the model's TypeScript.
const fs = require('node:fs');
const path = require('node:path');
const ts = require(require.resolve('typescript', { paths: [path.resolve('frontend')] }));
const {role, files, addition} = JSON.parse(fs.readFileSync(0, 'utf8'));

function reject(message) {
  console.error(message);
  process.exit(1);
}

function parse(name, source) {
  const tree = ts.createSourceFile(name, source, ts.ScriptTarget.Latest, true);
  if (tree.parseDiagnostics.length) {
    const d = tree.parseDiagnostics[0];
    reject(name + ': ' + ts.flattenDiagnosticMessageText(d.messageText, '\n') +
      ' Check for a duplicate method body. Replace only the existing statement, never the signature.');
  }
  return tree;
}

for (const [name, source] of Object.entries(files)) {
  const tree = parse(name, source);
  if (role === 'qa') continue;
  const cls = tree.statements.find(n => ts.isClassDeclaration(n) && n.name?.text === 'TwitchComponent');
  if (!cls) reject('Preserve TwitchComponent.');
  const methods = name => cls.members.filter(m => ts.isMethodDeclaration(m) && m.name.getText() === name);
  const status = methods('loadStatus');
  if (status.length !== 1 || methods('ngOnInit').length !== 1 ||
      methods('ngOnInit')[0].getText().includes('this.loadTopGames(') ||
      (status[0].getText().match(/this\.loadTopGames\(/g) || []).length !== 1 ||
      (status[0].getText().match(/this\.status\.set\(/g) || []).length !== 1) {
    reject('Do not change this.loadStatus() in ngOnInit. Remove only void this.loadTopGames(); there. In loadStatus extend this.status.set(status); with the conditional void this.loadTopGames(); using status?.configured and !status.needsAuthorization.');
  }
  if (/^[ \t]{8,}void this\.loadFollows\(\);/m.test(source)) {
    reject('Remove the entire line including its four leading spaces and newline. Preserve indentation of loadFollows.');
  }
}

if (role !== 'qa') process.exit(0);

// Verify assertions separately from the implementation, using the backend contract.
const tests = parse('candidate.spec.ts', addition);
const seen = new Set();
const hint = 'Use two it blocks with await build({twitchStatus: vi.fn().mockResolvedValue(status({...}))}); ' +
  'and expect(bridge.twitchTopGames). For needsAuthorization:true expect .not.toHaveBeenCalled(); ' +
  'for needsAuthorization:false, canMint:true, connected:false expect .toHaveBeenCalledWith(12);';
let cases = tests.statements;
const wrapper = cases[0]?.expression;
if (cases.length === 1 && wrapper && ts.isCallExpression(wrapper) &&
    wrapper.expression.getText() === 'describe') {
  cases = wrapper.arguments[1]?.body?.statements ?? [];
}
for (const statement of cases) {
  const call = statement.expression;
  if (!call || !ts.isCallExpression(call) || !['it', 'test'].includes(call.expression.getText())) reject(hint);
  const steps = call.arguments[1]?.body?.statements;
  if (steps?.length !== 2) reject(hint);
  const setup = steps[0].getText().replace(/\s/g, '');
  const assertion = steps[1].getText().replace(/\s|;/g, '');
  if (!setup.startsWith('awaitbuild({twitchStatus:vi.fn().mockResolvedValue(status({')) reject(hint);
  const flags = {};
  const statusCall = steps[0].expression?.expression?.arguments?.[0]?.properties?.[0]?.initializer?.arguments?.[0];
  for (const prop of statusCall?.arguments?.[0]?.properties ?? []) {
    const value = prop.initializer?.getText();
    if (!['true', 'false'].includes(value)) reject(hint);
    flags[prop.name.getText()] = value === 'true';
  }
  const {configured, canMint, connected, needsAuthorization} = flags;
  if (configured !== true || connected !== false || typeof canMint !== 'boolean' ||
      needsAuthorization !== !canMint) reject(hint);
  const expected = canMint ? 'toHaveBeenCalledWith(12)' : 'not.toHaveBeenCalled()';
  if (assertion !== 'expect(bridge.twitchTopGames).' + expected) {
    reject('Wrong expectation for canMint=' + canMint + '. A confidential client mints a token even when disconnected. ' + hint);
  }
  seen.add(canMint);
}
if (seen.size !== 2 || cases.length !== 2) reject(hint);
