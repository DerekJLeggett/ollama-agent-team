// Usage: node check-typescript.cjs frontend/tsconfig.app.json
// Type-check edited files against their actual imports, entirely in memory.
const path = require('node:path');
const fs = require('node:fs');
const config = path.resolve(process.argv[2]);
const ts = require(require.resolve('typescript', {paths: [path.dirname(config)]}));
const {files} = JSON.parse(fs.readFileSync(0, 'utf8'));
const parsed = ts.getParsedCommandLineOfConfigFile(config, {noEmit: true}, {
  ...ts.sys,
  onUnRecoverableConfigFileDiagnostic(d) {
    throw new Error(ts.flattenDiagnosticMessageText(d.messageText, '\n'));
  },
});
const host = ts.createCompilerHost(parsed.options);
const key = name => host.getCanonicalFileName(path.resolve(name));
const included = new Set(parsed.fileNames.map(key));
const overlay = new Map(Object.entries(files)
  .map(([name, text]) => [key(name), text])
  .filter(([name]) => included.has(name)));
const errors = [...parsed.errors];
if (overlay.size) {
  const read = host.readFile;
  host.readFile = name => overlay.get(key(name)) ?? read(name);
  const program = ts.createProgram(parsed.fileNames, parsed.options, host);
  for (const file of program.getSourceFiles()) {
    if (!overlay.has(key(file.fileName))) continue;
    overlay.delete(key(file.fileName));
    const syntax = program.getSyntacticDiagnostics(file);
    errors.push(...(syntax.length ? syntax : program.getSemanticDiagnostics(file)));
  }
  if (overlay.size) throw new Error('Edited TypeScript file missing from program');
}
if (errors.length) {
  console.error(ts.formatDiagnostics(errors.slice(0, 5), host));
  for (const d of errors.slice(0, 3)) {
    if (!d.file || d.start === undefined) continue;
    const {line} = d.file.getLineAndCharacterOfPosition(d.start);
    console.error('Rejected line: ' + d.file.text.split(/\r?\n/)[line].trim());
    if (d.code === 18047 || d.code === 18048) {
      const expr = d.file.text.slice(d.start).match(/^([\w$]+)\.([\w$]+)/);
      if (expr) console.error('Guard the first access, e.g. ' + expr[1] + '?.' + expr[2] +
        ' in the condition. Preserve assignments and unrelated statements.');
    }
  }
  process.exitCode = 1;
}
