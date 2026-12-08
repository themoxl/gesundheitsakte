import { useMemo } from 'react';
import type { ReactNode } from 'react';
import './markdown.css';

/*
 * Markdown aus Modellantworten als React-Elemente (Port aus Thea, siehe HERKUNFT.md). Es entsteht nie HTML
 * aus dem Text: Tags im Text bleiben Text, Links gehen nur auf http und https (thea.md §8), öffnen ein neues
 * Fenster und tragen rel="noreferrer". Ausrichtung in Tabellen über `data-align`, nie über Inline-Stile.
 */

const FENCE = /^ {0,3}(`{3,}|~{3,})(.*)$/;
const HEADING = /^ {0,3}(#{1,6})(?:[ \t]+(.*?))?(?:[ \t]+#+)?[ \t]*$/;
const RULE = /^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$/;
const QUOTE = /^ {0,3}>[ \t]?(.*)$/;
const BULLET = /^( *)([-*+])(?:[ \t]+(.*))?$/;
const ORDERED = /^( *)(\d{1,9})([.)])(?:[ \t]+(.*))?$/;
const SEPARATOR = /^ {0,3}\|?[ \t]*:?-+:?[ \t]*(?:\|[ \t]*:?-+:?[ \t]*)*\|?[ \t]*$/;
const PUNCTUATION = /^[!-/:-@[-`{-~]$/;
const WORD = /[\p{L}\p{N}]/u;
const SPACE = /\s/;

type Align = 'left' | 'center' | 'right' | undefined;

interface Marker {
  indent: number;
  ordered: boolean;
  number: number;
  content: string;
  /** Einrückung des Inhalts hinter dem Zeichen. */
  width: number;
}

function normalize(text: string): string {
  return text.replace(/\r\n?/g, '\n').replace(/^\t+/gm, (tabs) => '    '.repeat(tabs.length));
}

function indentOf(line: string): number {
  return line.length - line.trimStart().length;
}

function marker(line: string): Marker | null {
  if (RULE.test(line)) return null;
  const bullet = BULLET.exec(line);
  if (bullet) {
    const content = bullet[3] ?? '';
    return { indent: bullet[1].length, ordered: false, number: 1, content, width: content ? line.length - content.length - bullet[1].length : 2 };
  }
  const ordered = ORDERED.exec(line);
  if (!ordered) return null;
  const content = ordered[4] ?? '';
  return {
    indent: ordered[1].length, ordered: true, number: Number(ordered[2]), content,
    width: content ? line.length - content.length - ordered[1].length : ordered[2].length + 2,
  };
}

function cells(line: string): string[] {
  let value = line.trim();
  if (value.startsWith('|')) value = value.slice(1);
  if (value.endsWith('|') && !value.endsWith('\\|')) value = value.slice(0, -1);
  return value.split(/(?<!\\)\|/).map((cell) => cell.trim().replaceAll('\\|', '|'));
}

function tableStart(lines: string[], index: number): boolean {
  const head = lines[index];
  const separator = lines[index + 1];
  return head.includes('|') && separator !== undefined && separator.includes('|') && SEPARATOR.test(separator) &&
    cells(head).length === cells(separator).length;
}

function startsBlock(lines: string[], index: number): boolean {
  const line = lines[index];
  return FENCE.test(line) || HEADING.test(line) || RULE.test(line) || QUOTE.test(line) || marker(line) !== null || tableStart(lines, index);
}

function blocks(lines: string[], key: string): ReactNode[] {
  const out: ReactNode[] = [];
  let index = 0;
  while (index < lines.length) {
    const line = lines[index];
    const id = `${key}.${index}`;
    if (!line.trim()) {
      index++;
      continue;
    }
    const fence = FENCE.exec(line);
    if (fence && !(fence[1].startsWith('`') && fence[2].includes('`'))) {
      const indent = indentOf(line);
      const body: string[] = [];
      index++;
      while (index < lines.length) {
        const closing = /^ {0,3}(`{3,}|~{3,})[ \t]*$/.exec(lines[index]);
        if (closing && closing[1][0] === fence[1][0] && closing[1].length >= fence[1].length) break;
        body.push(lines[index].slice(Math.min(indent, indentOf(lines[index]))));
        index++;
      }
      index++;
      const language = fence[2].trim().split(/\s+/)[0] || undefined;
      out.push(<pre key={id} data-language={language}><code>{body.join('\n')}</code></pre>);
      continue;
    }
    const heading = HEADING.exec(line);
    if (heading) {
      const Tag = `h${Math.min(6, heading[1].length + 2)}` as 'h3' | 'h4' | 'h5' | 'h6';
      if (heading[2]) out.push(<Tag key={id}>{inline(heading[2], id)}</Tag>);
      index++;
      continue;
    }
    if (RULE.test(line)) {
      out.push(<hr key={id} />);
      index++;
      continue;
    }
    if (QUOTE.test(line)) {
      const quoted: string[] = [];
      while (index < lines.length && lines[index].trim()) {
        const part = QUOTE.exec(lines[index]);
        if (!part && startsBlock(lines, index)) break;
        quoted.push(part ? part[1] : lines[index]);
        index++;
      }
      out.push(<blockquote key={id}>{blocks(quoted, id)}</blockquote>);
      continue;
    }
    if (tableStart(lines, index)) {
      const head = cells(line);
      const align: Align[] = cells(lines[index + 1]).map((cell) =>
        cell.startsWith(':') && cell.endsWith(':') ? 'center' : cell.endsWith(':') ? 'right' : cell.startsWith(':') ? 'left' : undefined);
      const rows: string[][] = [];
      index += 2;
      while (index < lines.length && lines[index].trim() && lines[index].includes('|')) {
        const row = cells(lines[index]);
        rows.push(head.map((_, column) => row[column] ?? ''));
        index++;
      }
      out.push(
        <div className="answer-table" key={id}>
          <table>
            <thead><tr>{head.map((cell, column) => <th scope="col" key={column} data-align={align[column]}>{inline(cell, `${id}h${column}`)}</th>)}</tr></thead>
            <tbody>{rows.map((row, number) => <tr key={number}>
              {row.map((cell, column) => <td key={column} data-align={align[column]}>{inline(cell, `${id}r${number}c${column}`)}</td>)}
            </tr>)}</tbody>
          </table>
        </div>,
      );
      continue;
    }
    const first = marker(line);
    if (first) {
      const [list, next] = listBlock(lines, index, first, id);
      out.push(list);
      index = next;
      continue;
    }
    const paragraph = [line.trim()];
    index++;
    while (index < lines.length && lines[index].trim() && !startsBlock(lines, index)) {
      paragraph.push(lines[index].trim());
      index++;
    }
    out.push(<p key={id}>{inline(paragraph.join('\n'), id)}</p>);
  }
  return out;
}

/** Eine Liste ab `start`: Punkte gleicher Art und Einrückung; tiefer Eingerücktes gehört zum Punkt davor. */
function listBlock(lines: string[], start: number, first: Marker, key: string): [ReactNode, number] {
  const items: string[][] = [];
  let current: string[] = [];
  let content = 0;
  let index = start;
  while (index < lines.length) {
    const line = lines[index];
    if (!line.trim()) {
      let next = index + 1;
      while (next < lines.length && !lines[next].trim()) next++;
      const following = next < lines.length ? marker(lines[next]) : null;
      const continues = next < lines.length && (indentOf(lines[next]) > first.indent ||
        (following !== null && following.indent === first.indent && following.ordered === first.ordered));
      if (!continues) break;
      for (; index < next; index++) current.push('');
      continue;
    }
    const found = marker(line);
    if (found && found.indent === first.indent && found.ordered === first.ordered) {
      current = [found.content];
      items.push(current);
      content = found.indent + found.width;
      index++;
      continue;
    }
    const indent = indentOf(line);
    if (indent > first.indent) {
      current.push(line.slice(Math.min(indent, content)));
    } else if (!found && lines[index - 1].trim() && !startsBlock(lines, index)) {
      current.push(line.trim());
    } else {
      break;
    }
    index++;
  }
  const entries = items.map((item, number) => <li key={number}>{blocks(item, `${key}i${number}`)}</li>);
  const list = first.ordered
    ? <ol key={key} start={first.number === 1 ? undefined : first.number}>{entries}</ol>
    : <ul key={key}>{entries}</ul>;
  return [list, index];
}

function run(text: string, index: number, character: string): number {
  let end = index;
  while (text[end] === character) end++;
  return end - index;
}

/** Ende eines Codeabschnitts: dieselbe Zahl Backticks, nicht mehr und nicht weniger. */
function codeEnd(text: string, from: number, length: number): number {
  for (let index = from; index < text.length; index++) {
    if (text[index] !== '`') continue;
    const found = run(text, index, '`');
    if (found === length) return index;
    index += found - 1;
  }
  return -1;
}

/** Schließendes Zeichen einer Hervorhebung ab `from`; liefert den Anfang des Schließers oder -1. */
function closing(text: string, from: number, character: string, size: number): number {
  let index = from;
  while (index < text.length) {
    const current = text[index];
    if (current === '\\') {
      index += 2;
      continue;
    }
    if (current === '`') {
      const length = run(text, index, '`');
      const end = codeEnd(text, index + length, length);
      index = end < 0 ? index + length : end + length;
      continue;
    }
    if (current === character) {
      const length = run(text, index, character);
      const after = text[index + length] ?? ' ';
      const fits = index > from && !SPACE.test(text[index - 1]) && (character !== '_' || !WORD.test(after));
      if (fits && length >= size && !(size === 1 && length === 2)) return index + length - size;
      index += length;
      continue;
    }
    index++;
  }
  return -1;
}

function safeHref(raw: string): string | null {
  const value = raw.trim();
  if (!/^https?:\/\//i.test(value)) return null;
  try {
    const url = new URL(value);
    return ['http:', 'https:'].includes(url.protocol) ? url.href : null;
  } catch {
    return null;
  }
}

/** Satzzeichen am Ende einer nackten Adresse gehören zum Satz, eine überzählige Klammer auch. */
function trimUrl(url: string): string {
  let value = url;
  for (;;) {
    const last = value.at(-1) ?? '';
    if ('.,;:!?\'"“”»›*_'.includes(last) && value.length > 1) {
      value = value.slice(0, -1);
    } else if (last === ')' && value.split('(').length < value.split(')').length) {
      value = value.slice(0, -1);
    } else {
      return value;
    }
  }
}

/** `[Text](Ziel "Titel")` ab `start` (auf der öffnenden Klammer). */
function linkAt(text: string, start: number): { label: string; url: string; end: number } | null {
  let depth = 0;
  let close = start;
  for (; close < text.length; close++) {
    const current = text[close];
    if (current === '\\') {
      close++;
    } else if (current === '[') {
      depth++;
    } else if (current === ']' && --depth === 0) {
      break;
    }
  }
  if (close >= text.length || text[close + 1] !== '(') return null;
  let index = close + 2;
  while (text[index] === ' ') index++;
  let url: string;
  if (text[index] === '<') {
    const end = text.indexOf('>', index);
    if (end < 0) return null;
    url = text.slice(index + 1, end);
    index = end + 1;
  } else {
    const begin = index;
    let parens = 0;
    while (index < text.length && !SPACE.test(text[index])) {
      if (text[index] === '(') parens++;
      else if (text[index] === ')' && parens-- === 0) break;
      index++;
    }
    url = text.slice(begin, index);
  }
  while (text[index] === ' ') index++;
  const quote = text[index];
  if (quote === '"' || quote === '\'') {
    const end = text.indexOf(quote, index + 1);
    if (end < 0) return null;
    index = end + 1;
    while (text[index] === ' ') index++;
  }
  if (text[index] !== ')') return null;
  return { label: text.slice(start + 1, close), url, end: index + 1 };
}

function link(href: string, children: ReactNode, key: string): ReactNode {
  return <a key={key} href={href} target="_blank" rel="noreferrer">{children}</a>;
}

/** Text einer Zeile oder eines Absatzes; Zeilenumbrüche bleiben Umbrüche. */
function inline(text: string, key: string): ReactNode[] {
  const out: ReactNode[] = [];
  let plain = '';
  let count = 0;
  const id = () => `${key}:${count++}`;
  const flush = () => {
    if (!plain) return;
    plain.split('\n').forEach((part, line) => {
      if (line > 0) out.push(<br key={id()} />);
      if (part) out.push(part);
    });
    plain = '';
  };
  const push = (node: ReactNode) => {
    flush();
    out.push(node);
  };
  let index = 0;
  while (index < text.length) {
    const current = text[index];
    if (current === '\\' && PUNCTUATION.test(text[index + 1] ?? '')) {
      plain += text[index + 1];
      index += 2;
      continue;
    }
    if (current === '`') {
      const length = run(text, index, '`');
      const end = codeEnd(text, index + length, length);
      if (end >= 0) {
        let code = text.slice(index + length, end).replace(/\n/g, ' ');
        if (code.length > 2 && code.startsWith(' ') && code.endsWith(' ') && code.trim()) code = code.slice(1, -1);
        push(<code key={id()}>{code}</code>);
        index = end + length;
      } else {
        plain += text.slice(index, index + length);
        index += length;
      }
      continue;
    }
    if (current === '<') {
      const auto = /^<(https?:\/\/[^\s<>]+)>/i.exec(text.slice(index, index + 2048));
      const href = auto ? safeHref(auto[1]) : null;
      if (auto && href) {
        push(link(href, auto[1], id()));
        index += auto[0].length;
        continue;
      }
    }
    if (current === '[' || (current === '!' && text[index + 1] === '[')) {
      const found = linkAt(text, current === '!' ? index + 1 : index);
      if (found) {
        const label = inline(found.label, id());
        const href = safeHref(found.url);
        push(href ? link(href, label, id()) : <span key={id()}>{label}</span>);
        index = found.end;
        continue;
      }
    }
    if (current === '*' || current === '_' || current === '~') {
      const length = run(text, index, current);
      const opens = !SPACE.test(text[index + length] ?? ' ') && (current !== '_' || index === 0 || !WORD.test(text[index - 1]));
      const size = current === '~' ? (length === 2 ? 2 : 0) : Math.min(length, 2);
      const end = opens && size ? closing(text, index + size, current, size) : -1;
      if (end >= 0) {
        const inner = inline(text.slice(index + size, end), id());
        push(current === '~' ? <del key={id()}>{inner}</del> : size === 2 ? <strong key={id()}>{inner}</strong> : <em key={id()}>{inner}</em>);
        index = end + size;
      } else {
        plain += text.slice(index, index + length);
        index += length;
      }
      continue;
    }
    if ((current === 'h' || current === 'H') && (index === 0 || !WORD.test(text[index - 1]))) {
      const bare = /^https?:\/\/[^\s<>]+/i.exec(text.slice(index, index + 2048));
      const url = bare ? trimUrl(bare[0]) : '';
      const href = url ? safeHref(url) : null;
      if (href) {
        push(link(href, url, id()));
        index += url.length;
        continue;
      }
    }
    plain += current;
    index++;
  }
  flush();
  return out;
}

/**
 * Das unfertige Ende einer gestreamten Antwort so, wie es fertig aussehen wird: Begonnenes Fett gilt schon,
 * ein einzelnes Zeichen, das eine Auszeichnung erst beginnt, wartet, ebenso eine halbe Tabelle, eine nackte
 * Raute, ein Aufzählungszeichen ohne Text und das Ziel eines Links, dessen Text schon steht.
 */
export function settle(text: string): string {
  const lines = text.split('\n');
  let fenced = false;
  for (const line of lines) if (FENCE.test(line)) fenced = !fenced;
  if (fenced) return text;
  const complete = text.endsWith('\n');
  let end = lines.length;
  while (end > 0 && !lines[end - 1].trim()) end--;
  let first = end;
  while (first > 0 && lines[first - 1].trimStart().startsWith('|')) first--;
  if (first < end) {
    const rows = complete ? end : end - 1;
    const table = rows - first >= 2 && SEPARATOR.test(lines[first + 1]) && cells(lines[first]).length === cells(lines[first + 1]).length;
    return lines.slice(0, table ? rows : first).join('\n');
  }
  if (end === 0) return '';
  let last = lines[end - 1];
  if (/^ {0,3}(?:#{1,6}|`{1,2}|~{1,2}|[-*+]|\d{1,9}[.)])[ \t]*$/.test(last)) return lines.slice(0, end - 1).join('\n');
  last = last.replace(/\[([^\][]*)\]\([^()\s]*$/, '$1');
  const stars = /(\*+)$/.exec(last);
  const trailing = stars ? stars[1].length : 0;
  const body = last.slice(0, last.length - trailing);
  let doubled = 0;
  for (const found of body.matchAll(/(?<!\\)\*+/g)) doubled += Math.floor(found[0].length / 2);
  if (doubled % 2 === 1) {
    last = body + '**';
  } else if (trailing > 0 && (body === '' || SPACE.test(body.at(-1) ?? ''))) {
    last = body.trimEnd();
  }
  const ticks = (last.match(/(?<!\\)`/g) ?? []).length;
  if (ticks % 2 === 1) last = /(?:^|\s)`$/.test(last) ? last.slice(0, -1).trimEnd() : last + '`';
  return [...lines.slice(0, end - 1), last].join('\n');
}

/** Antworttext als Markdown; `streaming` zeigt das unfertige Ende ohne halbe Auszeichnungen. */
export function Markdown({ text, streaming = false, className }: { text: string; streaming?: boolean; className?: string }) {
  const content = useMemo(() => {
    const source = normalize(text);
    return blocks((streaming ? settle(source) : source).split('\n'), 'm');
  }, [text, streaming]);
  return <div className={'markdown thea-md' + (className ? ' ' + className : '')}>{content}</div>;
}

/** Eine Zeile mit Hervorhebungen, Code und Links, etwa die Einzelheiten eines Werkzeugschritts. */
export function InlineMarkdown({ text }: { text: string }) {
  return <>{inline(normalize(text), 'i')}</>;
}
