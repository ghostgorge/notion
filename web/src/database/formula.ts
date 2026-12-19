// 数据库公式：一个小型表达式语言，在前端计算。
//
//   prop("单价") * prop("数量")
//   if(prop("完成"), "✅", "进行中")
//   dateBetween(prop("截止日期"), now(), "days") + " 天"
//
// 运算符：+ - * / %  == != > < >= <=  and or not；字符串用双引号；+ 两侧有字符串时做拼接。

export type FValue = number | string | boolean | Date | null | FValue[]

type Token = { t: 'num'; v: number } | { t: 'str'; v: string } | { t: 'id'; v: string } | { t: 'op'; v: string }

function tokenize(src: string): Token[] {
  const out: Token[] = []
  let i = 0
  while (i < src.length) {
    const c = src[i]
    if (/\s/.test(c)) {
      i++
    } else if (/[0-9.]/.test(c)) {
      let j = i
      while (j < src.length && /[0-9.]/.test(src[j])) j++
      out.push({ t: 'num', v: parseFloat(src.slice(i, j)) })
      i = j
    } else if (c === '"' || c === '“' || c === '”' || c === "'") {
      const close = c === '“' ? '”' : c
      let j = i + 1
      let s = ''
      while (j < src.length && src[j] !== close && !(close === '"' && src[j] === '”')) {
        if (src[j] === '\\' && j + 1 < src.length) j++
        s += src[j++]
      }
      if (j >= src.length) throw new Error('字符串缺少结束引号')
      out.push({ t: 'str', v: s })
      i = j + 1
    } else if (/[A-Za-z_\u4e00-\u9fa5]/.test(c)) {
      let j = i
      while (j < src.length && /[A-Za-z0-9_\u4e00-\u9fa5]/.test(src[j])) j++
      out.push({ t: 'id', v: src.slice(i, j) })
      i = j
    } else {
      const two = src.slice(i, i + 2)
      if (['==', '!=', '>=', '<=', '&&', '||'].includes(two)) {
        out.push({ t: 'op', v: two === '&&' ? 'and' : two === '||' ? 'or' : two })
        i += 2
      } else if ('+-*/%()<>,!，（）'.includes(c)) {
        const map: Record<string, string> = { '，': ',', '（': '(', '）': ')', '!': 'not' }
        out.push({ t: 'op', v: map[c] ?? c })
        i++
      } else {
        throw new Error(`无法识别的字符「${c}」`)
      }
    }
  }
  return out
}

type Node =
  | { k: 'lit'; v: FValue }
  | { k: 'call'; name: string; args: Node[] }
  | { k: 'bin'; op: string; a: Node; b: Node }
  | { k: 'un'; op: string; a: Node }

const PREC: Record<string, number> = { or: 1, and: 2, '==': 3, '!=': 3, '>': 4, '<': 4, '>=': 4, '<=': 4, '+': 5, '-': 5, '*': 6, '/': 6, '%': 6 }

export function parse(src: string): Node {
  const toks = tokenize(src)
  let pos = 0
  const peek = () => toks[pos]
  const isOp = (v: string) => peek()?.t === 'op' && peek().v === v || (peek()?.t === 'id' && peek().v === v && (v === 'and' || v === 'or' || v === 'not'))
  const expect = (v: string) => {
    if (!isOp(v)) throw new Error(`缺少「${v}」`)
    pos++
  }

  const primary = (): Node => {
    const tok = toks[pos++]
    if (!tok) throw new Error('公式不完整')
    if (tok.t === 'num') return { k: 'lit', v: tok.v }
    if (tok.t === 'str') return { k: 'lit', v: tok.v }
    if (tok.t === 'op' && tok.v === '(') {
      const e = expr(0)
      expect(')')
      return e
    }
    if (tok.t === 'op' && (tok.v === '-' || tok.v === 'not')) return { k: 'un', op: tok.v, a: unary() }
    if (tok.t === 'id') {
      if (tok.v === 'true' || tok.v === '真') return { k: 'lit', v: true }
      if (tok.v === 'false' || tok.v === '假') return { k: 'lit', v: false }
      if (tok.v === 'not') return { k: 'un', op: 'not', a: unary() }
      expect('(')
      const args: Node[] = []
      if (!isOp(')')) {
        args.push(expr(0))
        while (isOp(',')) {
          pos++
          args.push(expr(0))
        }
      }
      expect(')')
      return { k: 'call', name: tok.v, args }
    }
    throw new Error(`意外的「${tok.v}」`)
  }
  const unary = (): Node => primary()

  const expr = (min: number): Node => {
    let left = unary()
    for (;;) {
      const tok = peek()
      if (!tok) break
      const op = tok.t === 'op' ? tok.v : tok.t === 'id' && (tok.v === 'and' || tok.v === 'or') ? tok.v : null
      if (!op || PREC[op] === undefined || PREC[op] < min) break
      pos++
      const right = expr(PREC[op] + 1)
      left = { k: 'bin', op, a: left, b: right }
    }
    return left
  }

  const tree = expr(0)
  if (pos < toks.length) throw new Error(`多余的「${(toks[pos] as { v: unknown }).v}」`)
  return tree
}

const num = (v: FValue): number => {
  if (typeof v === 'number') return v
  if (typeof v === 'boolean') return v ? 1 : 0
  if (v instanceof Date) return v.getTime()
  if (typeof v === 'string' && v.trim() !== '' && !isNaN(Number(v))) return Number(v)
  if (Array.isArray(v)) return v.length
  return 0
}

export function toText(v: FValue): string {
  if (v === null || v === undefined) return ''
  if (typeof v === 'number') return Number.isInteger(v) ? String(v) : String(Math.round(v * 1e6) / 1e6)
  if (typeof v === 'boolean') return v ? '是' : '否'
  if (v instanceof Date) return formatDate(v, 'YYYY-MM-DD')
  if (Array.isArray(v)) return v.map(toText).join(', ')
  return v
}

const truthy = (v: FValue) => !(v === null || v === false || v === 0 || v === '' || (Array.isArray(v) && v.length === 0))

const pad = (n: number) => String(n).padStart(2, '0')
function formatDate(d: Date, fmt: string): string {
  return fmt
    .replace('YYYY', String(d.getFullYear()))
    .replace('MM', pad(d.getMonth() + 1))
    .replace('DD', pad(d.getDate()))
    .replace('HH', pad(d.getHours()))
    .replace('mm', pad(d.getMinutes()))
}

const UNIT_MS: Record<string, number> = { minutes: 6e4, 分钟: 6e4, hours: 36e5, 小时: 36e5, days: 864e5, 天: 864e5, weeks: 6048e5, 周: 6048e5 }

function toDate(v: FValue): Date | null {
  if (v instanceof Date) return v
  if (typeof v === 'string' && v) {
    const d = new Date(v.length === 10 ? `${v}T00:00:00` : v)
    return isNaN(d.getTime()) ? null : d
  }
  if (typeof v === 'number') return new Date(v)
  return null
}

const FUNCS: Record<string, (args: FValue[]) => FValue> = {
  if: ([c, a, b]) => (truthy(c) ? a ?? null : b ?? null),
  concat: (args) => args.map(toText).join(''),
  length: ([v]) => (Array.isArray(v) ? v.length : toText(v).length),
  round: ([v, d]) => {
    const f = Math.pow(10, num(d ?? 0))
    return Math.round(num(v) * f) / f
  },
  abs: ([v]) => Math.abs(num(v)),
  floor: ([v]) => Math.floor(num(v)),
  ceil: ([v]) => Math.ceil(num(v)),
  min: (args) => Math.min(...args.flat().map(num)),
  max: (args) => Math.max(...args.flat().map(num)),
  sum: (args) => args.flat().reduce<number>((s, v) => s + num(v), 0),
  toNumber: ([v]) => num(v),
  format: ([v]) => toText(v),
  lower: ([v]) => toText(v).toLowerCase(),
  upper: ([v]) => toText(v).toUpperCase(),
  contains: ([s, sub]) => (Array.isArray(s) ? s.map(toText).includes(toText(sub)) : toText(s).includes(toText(sub))),
  empty: ([v]) => !truthy(v),
  now: () => new Date(),
  today: () => {
    const d = new Date()
    d.setHours(0, 0, 0, 0)
    return d
  },
  dateBetween: ([a, b, unit]) => {
    const da = toDate(a)
    const db = toDate(b)
    if (!da || !db) return null
    const u = toText(unit ?? 'days')
    if (u === 'months' || u === '月') return (da.getFullYear() - db.getFullYear()) * 12 + da.getMonth() - db.getMonth()
    if (u === 'years' || u === '年') return da.getFullYear() - db.getFullYear()
    return Math.trunc((da.getTime() - db.getTime()) / (UNIT_MS[u] ?? UNIT_MS.days))
  },
  dateAdd: ([d, n, unit]) => {
    const base = toDate(d)
    if (!base) return null
    const u = toText(unit ?? 'days')
    const out = new Date(base)
    if (u === 'months' || u === '月') out.setMonth(out.getMonth() + num(n))
    else if (u === 'years' || u === '年') out.setFullYear(out.getFullYear() + num(n))
    else out.setTime(out.getTime() + num(n) * (UNIT_MS[u] ?? UNIT_MS.days))
    return out
  },
  formatDate: ([d, fmt]) => {
    const date = toDate(d)
    return date ? formatDate(date, toText(fmt ?? 'YYYY-MM-DD')) : ''
  },
}
FUNCS['如果'] = FUNCS.if

export function evaluate(node: Node, prop: (name: string) => FValue): FValue {
  switch (node.k) {
    case 'lit':
      return node.v
    case 'un': {
      const v = evaluate(node.a, prop)
      return node.op === '-' ? -num(v) : !truthy(v)
    }
    case 'bin': {
      if (node.op === 'and') return truthy(evaluate(node.a, prop)) && truthy(evaluate(node.b, prop))
      if (node.op === 'or') return truthy(evaluate(node.a, prop)) || truthy(evaluate(node.b, prop))
      const a = evaluate(node.a, prop)
      const b = evaluate(node.b, prop)
      switch (node.op) {
        case '+':
          if (typeof a === 'string' || typeof b === 'string') return toText(a) + toText(b)
          return num(a) + num(b)
        case '-':
          return num(a) - num(b)
        case '*':
          return num(a) * num(b)
        case '/':
          return num(b) === 0 ? null : num(a) / num(b)
        case '%':
          return num(b) === 0 ? null : num(a) % num(b)
        case '==':
          return toText(a) === toText(b)
        case '!=':
          return toText(a) !== toText(b)
        case '>':
          return num(a) > num(b)
        case '<':
          return num(a) < num(b)
        case '>=':
          return num(a) >= num(b)
        case '<=':
          return num(a) <= num(b)
      }
      return null
    }
    case 'call': {
      if (node.name === 'prop' || node.name === '字段') {
        return prop(toText(evaluate(node.args[0] ?? { k: 'lit', v: '' }, prop)))
      }
      if (node.name === 'if' || node.name === '如果') {
        // 惰性求值
        const [c, a, b] = node.args
        return truthy(c ? evaluate(c, prop) : null) ? (a ? evaluate(a, prop) : null) : b ? evaluate(b, prop) : null
      }
      const fn = FUNCS[node.name]
      if (!fn) throw new Error(`未知函数 ${node.name}()`)
      return fn(node.args.map((a) => evaluate(a, prop)))
    }
  }
}

const cache = new Map<string, Node | Error>()
export function compile(src: string): Node | Error {
  let hit = cache.get(src)
  if (!hit) {
    try {
      hit = parse(src)
    } catch (err) {
      hit = err instanceof Error ? err : new Error(String(err))
    }
    cache.set(src, hit)
  }
  return hit
}

export const FORMULA_HELP = `prop("字段名")  引用字段
+ - * / %  > < >= <= == !=  and or not
if(条件, 是, 否)  concat(a, b, …)  round(x, 位数)
length(x)  contains(文本, 片段)  empty(x)
now()  today()  dateBetween(日期1, 日期2, "days")
dateAdd(日期, 数量, "days")  formatDate(日期, "YYYY-MM-DD")`
