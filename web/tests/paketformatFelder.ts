// Syntaxprüfung der JSON-Leser: Feldzugriffe, einschließlich optionaler und destrukturierter Felder.
import ts from 'typescript';

export function lesefelder(quelltext: string, ausnahmen: Record<string, string> = {}): Record<string, string[]> {
  const datei = ts.createSourceFile('leser.ts', quelltext, ts.ScriptTarget.Latest, true);
  const felder = new Map<string, Set<string>>();
  const standard = new Set(['Array', 'Number', 'String', 'Object', 'Math', 'JSON']);
  const offen = new Set<string>();
  const verwendet = new Set<string>();
  const istLeser = (name: string): boolean => /^(parse|lese|statistik$|blatt$|isPose$)/.test(name);
  function grund(n: ts.Expression): ts.Expression {
    while (ts.isAsExpression(n) || ts.isParenthesizedExpression(n) || ts.isNonNullExpression(n)) n = n.expression;
    return n;
  }
  function objektname(n: ts.Expression): string | null {
    const o = grund(n);
    if (ts.isIdentifier(o)) return standard.has(o.text) ? null : o.text;
    if (ts.isPropertyAccessExpression(o)) {
      const basis = objektname(o.expression);
      return basis === null ? null : `${basis}.${o.name.text}`;
    }
    if (ts.isElementAccessExpression(o)) {
      const basis = objektname(o.expression);
      return basis === null ? null : `${basis}[]`;
    }
    return null;
  }
  function merken(funktion: string, objekt: ts.Expression, feld: string): void {
    const name = objektname(objekt);
    if (name === null) return;
    const key = `${funktion}:${name}`;
    if (!felder.has(key)) felder.set(key, new Set());
    felder.get(key)!.add(feld);
  }
  function werte(n: ts.Expression, bindungen: Map<string, string[]>): string[] | undefined {
    n = grund(n);
    if (ts.isStringLiteral(n)) return [n.text];
    if (ts.isIdentifier(n)) return bindungen.get(n.text);
    if (ts.isArrayLiteralExpression(n)) {
      const listen = n.elements.map(e => werte(e, bindungen));
      if (listen.every(l => l !== undefined)) return listen.flat();
    }
    return undefined;
  }
  function lesen(n: ts.Node, funktion = '', bindungen = new Map<string, string[]>()): void {
    if (ts.isBlock(n) || ts.isSourceFile(n)) bindungen = new Map(bindungen);
    if (ts.isFunctionDeclaration(n) && !istLeser(funktion)) funktion = n.name?.text ?? '';
    if (ts.isFunctionDeclaration(n) || ts.isFunctionExpression(n) || ts.isArrowFunction(n)) {
      bindungen = new Map(bindungen);
      for (const p of n.parameters) if (ts.isIdentifier(p.name)) bindungen.delete(p.name.text);
    }
    if (ts.isVariableDeclaration(n) && ts.isIdentifier(n.name)) {
      bindungen.delete(n.name.text);
      if (n.initializer) {
        const w = werte(n.initializer, bindungen);
        const konstant = ts.isVariableDeclarationList(n.parent) && (n.parent.flags & ts.NodeFlags.Const) !== 0;
        if (w && konstant) bindungen.set(n.name.text, w);
        if (ts.isArrowFunction(n.initializer) || ts.isFunctionExpression(n.initializer)) {
          lesen(n.initializer, istLeser(funktion) ? funktion : n.name.text, bindungen);
          return;
        }
      }
    }
    if (ts.isForOfStatement(n) && ts.isVariableDeclarationList(n.initializer)) {
      const lokal = new Map(bindungen);
      const name = n.initializer.declarations[0]?.name;
      if (name && ts.isIdentifier(name)) {
        lokal.delete(name.text);
        const w = werte(n.expression, bindungen);
        if (w) lokal.set(name.text, w);
      }
      lesen(n.expression, funktion, bindungen);
      lesen(n.statement, funktion, lokal);
      return;
    }
    if (istLeser(funktion)) {
      if (ts.isPropertyAccessExpression(n) && !(ts.isCallExpression(n.parent) && n.parent.expression === n))
        merken(funktion, n.expression, n.name.text);
      if (ts.isElementAccessExpression(n)) {
        const w = werte(n.argumentExpression, bindungen);
        if (w) for (const feld of w) merken(funktion, n.expression, feld);
        else if (!ts.isNumericLiteral(grund(n.argumentExpression))) {
          const key = `${funktion}:${n.getText(datei)}`;
          if (ausnahmen[key]?.trim()) verwendet.add(key);
          else offen.add(key);
        }
      }
      if (ts.isVariableDeclaration(n) && ts.isObjectBindingPattern(n.name) && n.initializer)
        for (const e of n.name.elements) merken(funktion, n.initializer, (e.propertyName ?? e.name).getText(datei));
      if (ts.isBinaryExpression(n) && n.operatorToken.kind === ts.SyntaxKind.InKeyword && ts.isStringLiteral(n.left))
        merken(funktion, n.right, n.left.text);
    }
    ts.forEachChild(n, child => lesen(child, funktion, bindungen));
  }
  lesen(datei);
  if (offen.size) throw new Error(`Unaufgelöste Feldzugriffe: ${[...offen].join(', ')}`);
  const ungenutzt = Object.keys(ausnahmen).filter(k => !verwendet.has(k));
  if (ungenutzt.length) throw new Error(`Ungenutzte Ausnahmen: ${ungenutzt.join(', ')}`);
  return Object.fromEntries([...felder.entries()].sort().map(([k, v]) => [k, [...v].sort()]));
}
