#!/usr/bin/env python3
"""対局の仕組み。候補を確かめ、対局を回し、結果をまとめる。標準ライブラリだけを使う。

  lab.py check [ファイル]      候補の書き方を確かめる（ファイルを省くと全部）
  lab.py plan                  次に回す候補を選ぶ（GitHub Actions用）
  lab.py play 名前 段階 番号 台数 出力  対局を回す（段階は select か confirm）
  lab.py judge 名前 フォルダ    選ぶ段階の結果から、確かめに進むか決める
  lab.py report 名前 フォルダ   results/ と RESULTS.md を書く
"""
import datetime, json, math, os, re, subprocess, sys, time, tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LAB = json.loads((ROOT / 'lab.json').read_text(encoding='utf-8'))
NAME = re.compile(r'^(\d{3})-[a-z0-9]+(-[a-z0-9]+)*$')
PROCESSES = 4  # 1台で並べる対局の数。変えると同じ種でも結果が変わる
PROGRESS_SECONDS = 60


def base_weights():
    return tomllib.loads((ROOT / 'weights/base.toml').read_text(encoding='utf-8'))


def read(weights, key):
    m = re.fullmatch(r'(\w+)\[(\d)\]', key)
    return weights[m[1]][int(m[2])] if m else weights[key]


def problems(path):
    """候補の悪い所を文で返す。空なら使える。"""
    path = Path(path)
    if not NAME.match(path.stem) or path.suffix != '.json':
        return ['ファイル名は 001-short-name.json の形（3桁の番号、英小文字・数字・ハイフン）にしてください']
    try:
        c = json.loads(path.read_text(encoding='utf-8'))
    except (ValueError, OSError) as e:
        return [f'JSONとして読めません: {e}']
    if not isinstance(c, dict) or set(c) != {'changes', 'idea'}:
        return ['書くのは "changes" と "idea" の2つだけです']
    out = []
    if not isinstance(c['idea'], str) or not 1 <= len(c['idea']) <= 300:
        out.append('"idea" には、ねらいを300字までで書いてください')
    changes = c['changes']
    if not isinstance(changes, dict) or not 1 <= len(changes) <= LAB['max_changes']:
        return out + [f'"changes" で変える重みは1〜{LAB["max_changes"]}個です']
    for key, value in changes.items():
        rule = LAB['weights'].get(key)
        if rule is None:
            out.append(f'{key} は動かせる重みではありません（lab.json の weights）')
        elif isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            out.append(f'{key} の値は数字にしてください')
        elif not rule['min'] <= value <= rule['max']:
            out.append(f'{key}={value} は範囲（{rule["min"]}〜{rule["max"]}）の外です')
        elif abs((value - rule['min']) / rule['step'] - round((value - rule['min']) / rule['step'])) > 1e-6:
            out.append(f'{key}={value} は {rule["min"]} から {rule["step"]} 刻みの値ではありません')
    if out:
        return out
    for other in sorted((ROOT / 'candidates').glob('*.json')):
        # 書き方の誤りで回さなかった候補は、直して出し直せるように比べない
        if other.stem < path.stem and not (result(other.stem) or {}).get('errors') and NAME.match(other.stem):
            if other.stem[:3] == path.stem[:3]:
                return [f'番号 {path.stem[:3]} は {other.stem} で使っています']
            try:
                same = json.loads(other.read_text(encoding='utf-8')).get('changes') == changes
            except (ValueError, AttributeError):
                same = False
            if same:
                return [f'{other.stem} と同じ中身です']
    return []


def result(name):
    p = ROOT / 'results' / f'{name}.json'
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else None


def now():
    return datetime.datetime.now(datetime.timezone.utc)


def pending():
    return [p for p in sorted((ROOT / 'candidates').glob('*.json')) if result(p.stem) is None]


def plan():
    since = now() - datetime.timedelta(days=1)
    done = [json.loads(p.read_text(encoding='utf-8')) for p in (ROOT / 'results').glob('*.json')]
    today = sum('select' in r and datetime.datetime.fromisoformat(r['finished']) > since for r in done)
    name = next((p.stem for p in pending() if not problems(p)), '')
    if name and today >= LAB['max_runs_per_day']:
        print(f'この24時間で{today}件回したので、今回は回しません（上限{LAB["max_runs_per_day"]}件）')
        name = ''
    for p in pending():
        for text in problems(p):
            print(f'使えない候補 {p.stem}: {text}')
    print(f'回す候補: {name or "なし"}')
    if os.environ.get('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as f:
            f.write(f'name={name}\n')


def toml(weights):
    def text(v):
        if isinstance(v, bool): return str(v).lower()
        if isinstance(v, list): return '[' + ', '.join(map(text, v)) + ']'
        return repr(v)
    return ''.join(f'{k} = {text(v)}\n' for k, v in weights.items())


def candidate_weights(name):
    w = base_weights()
    for key, value in json.loads((ROOT / 'candidates' / f'{name}.json').read_text(encoding='utf-8'))['changes'].items():
        m = re.fullmatch(r'(\w+)\[(\d)\]', key)
        if m: w[m[1]][int(m[2])] = float(value)
        else: w[key] = float(value)
    return w


def play(name, stage, shard, shards, out):
    path = ROOT / 'candidates' / f'{name}.json'
    bad = problems(path)
    if bad: sys.exit('\n'.join(bad))
    shard, shards = int(shard), int(shards)
    work = Path(out).resolve(); work.mkdir(parents=True, exist_ok=True)
    (work / 'candidate.toml').write_text(toml(candidate_weights(name)), encoding='utf-8')
    (work / 'base.toml').write_text(toml(base_weights()), encoding='utf-8')
    games = LAB[f'{stage}_games']
    lanes = shards * PROCESSES
    # 候補ごと・段階ごとに別のミノ順を使う
    first = 30000001 + int(name[:3]) * 10000 + (5000 if stage == 'confirm' else 0)
    arena = os.environ['ARENA']
    env = dict(os.environ, ARENA_HEIGHT_TIME='10:1.2,15:2.5')
    running = []
    for lane in range(shard * PROCESSES, (shard + 1) * PROCESSES):
        start, end = games * lane // lanes, games * (lane + 1) // lanes
        log = open(work / f'{stage}-{lane:02}.txt', 'w', encoding='utf-8')
        record = work / f'{stage}-{lane:02}.jsonl'
        running.append((lane, log, subprocess.Popen(
            [arena, '--a-weights', 'candidate.toml', '--b-weights', 'base.toml', '--games', str(end - start), '--threads', '1',
             '--width', '128', '--a-opening', 'ban_c4w', '--b-opening', 'ban_c4w', '--a-no-opponent', '--b-no-opponent',
             '--a-no-incoming', '--b-no-incoming', '--timed', '--max-pieces', '300', '--adjudicate',
             '--seed', str(first + start), '--record', str(record)], cwd=work, stdout=log, stderr=subprocess.STDOUT, env=env)))
    # 途中経過を1分ごとにログに出す（GitHubの画面で見られる）
    total, shown = games * (shard + 1) * PROCESSES // lanes - games * shard * PROCESSES // lanes, 0
    while any(p.poll() is None for _, _, p in running):
        time.sleep(1)
        shown += 1
        if shown % PROGRESS_SECONDS == 0: progress(work, stage, total)
    progress(work, stage, total)
    failed = [lane for lane, log, p in running if p.wait() != 0]
    if failed: sys.exit(f'対局が途中で止まりました: {failed}')
    print(f'{stage}: {shard + 1}台目の対局が終わりました')


def progress(work, stage, total):
    wins = losses = draws = 0
    for record in work.glob(f'{stage}-*.jsonl'):
        # 書いている途中の行（改行がまだ無い行）は数えない
        for line in record.read_text(encoding='utf-8').split('\n')[:-1]:
            winner = json.loads(line)['winner']
            wins += winner == 'A'; losses += winner == 'B'; draws += winner is None
    print(f'この台 {wins + losses + draws}/{total}局：候補の{wins}勝{losses}敗{draws}分', flush=True)


def collect(folder, stage):
    """対局の記録（1局1行）を数え、平均の表を局数で重み付けして足す。"""
    wins = losses = draws = 0
    seeds, sums, weight = set(), {'A': {}, 'B': {}}, 0
    for record in sorted(Path(folder).rglob(f'{stage}-*.jsonl')):
        games = [json.loads(line) for line in record.read_text(encoding='utf-8').splitlines() if line]
        for g in games:
            if g['seed'] in seeds: sys.exit(f'同じ対局が2回あります: {g["seed"]}')
            seeds.add(g['seed'])
            wins += g['winner'] == 'A'; losses += g['winner'] == 'B'; draws += g['winner'] is None
        header = None
        for line in record.with_suffix('.txt').read_text(encoding='utf-8').splitlines():
            if '攻撃/手' in line and 'テトリス' in line: header = line.split()
            elif header and re.match(r'[AB]:', line):
                numbers = line.split()[-len(header):]
                for key, v in zip(header, numbers): sums[line[0]][key] = sums[line[0]].get(key, 0) + float(v) * len(games)
        weight += len(games)
    if weight != LAB[f'{stage}_games']: sys.exit(f'{stage} の局数が足りません: {weight}')
    n = wins + losses
    p, z = wins / n, 1.96
    mid = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    keep = ['TSD', 'テトリス', 'B2B', '最大REN', '攻撃/手', '消去手%']
    return {'games': weight, 'wins': wins, 'losses': losses, 'draws': draws, 'rate': round(100 * p, 1),
            'low': round(100 * (mid - half), 1), 'high': round(100 * (mid + half), 1),
            'candidate': {k: round(sums['A'][k] / weight, 2) for k in keep}, 'base': {k: round(sums['B'][k] / weight, 2) for k in keep}}


def summary(r):
    return f'{r["wins"]}勝{r["losses"]}敗{r["draws"]}分 勝率{r["rate"]}%（{r["low"]}〜{r["high"]}%）'


def judge(name, folder):
    r = collect(folder, 'select')
    go = r['rate'] >= LAB['select_pass_percent']
    print(summary(r), '→ 確かめに進む' if go else '→ ここで終わり')
    if os.environ.get('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as f:
            f.write(f'confirm={"true" if go else "false"}\n')


def report(name, folder):
    (ROOT / 'results').mkdir(exist_ok=True)
    if name:
        r = {'name': name, 'finished': now().isoformat(timespec='seconds'), 'base': LAB['base'],
             **json.loads((ROOT / 'candidates' / f'{name}.json').read_text(encoding='utf-8')), 'select': collect(folder, 'select')}
        if r['select']['rate'] >= LAB['select_pass_percent']:
            r['confirm'] = collect(folder, 'confirm')
            low = r['confirm']['low']
            r['verdict'] = '合格' if low > 50 else '不合格（確かめで差が出なかった）'
        else:
            r['verdict'] = '不合格（選ぶ段階）'
        write(name, r)
    for p in pending():
        bad = problems(p)
        if bad and NAME.match(p.stem):
            write(p.stem, {'name': p.stem, 'finished': now().isoformat(timespec='seconds'), 'verdict': '回していない（書き方の誤り）', 'errors': bad})
    table()


def write(name, r):
    (ROOT / 'results' / f'{name}.json').write_text(json.dumps(r, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')


def cell(text):
    return re.sub(r'[|\r\n<>]', ' ', str(text))


def table():
    base = base_weights()
    rows = [json.loads(p.read_text(encoding='utf-8')) for p in sorted((ROOT / 'results').glob('*.json'))]
    out = ['# 結果の一覧', '', 'このファイルは対局の仕組みが書きます。手で直さないでください。', '',
           f'相手はいつも「{LAB["base"]}」。勝率は引き分けを除き、かっこは95%の誤差の範囲。', '',
           '| 候補 | 変えた重み | 選ぶ対局 | 確かめの対局 | 判定 |', '| --- | --- | --- | --- | --- |']
    show = lambda r: f'{r["rate"]}%（{r["low"]}〜{r["high"]}%）'
    for r in rows:
        changes = '、'.join(f'{k} {read(base, k):.2f}→{v}' for k, v in r.get('changes', {}).items()) or '—'
        out.append(f'| {r["name"]} | {cell(changes)} | {show(r["select"]) if "select" in r else "—"} | {show(r["confirm"]) if "confirm" in r else "—"} | {r["verdict"]} |')
    out += ['', '## 打ち方（1局の平均、候補／相手）', '', '| 候補 | TSD | テトリス | B2B | 最大REN | 攻撃/手 | 消した手の割合 |', '| --- | --- | --- | --- | --- | --- | --- |']
    for r in rows:
        s = r.get('confirm') or r.get('select')
        if s: out.append(f'| {r["name"]} | ' + ' | '.join(f'{s["candidate"][k]}／{s["base"][k]}' for k in ['TSD', 'テトリス', 'B2B', '最大REN', '攻撃/手', '消去手%']) + ' |')
    bad = [r for r in rows if r.get('errors')]
    bad += [{'name': p.name, 'errors': problems(p)} for p in sorted((ROOT / 'candidates').iterdir()) if not NAME.match(p.stem) or p.suffix != '.json']
    if bad:
        out += ['', '## 書き方の誤り', '']
        out += [f'- {r["name"]}：{cell("、".join(r["errors"]))}' for r in bad]
    (ROOT / 'RESULTS.md').write_text('\n'.join(out) + '\n', encoding='utf-8')


def check(paths):
    bad = False
    for p in map(Path, paths or sorted((ROOT / 'candidates').glob('*.json'))):
        text = problems(p)
        bad |= bool(text)
        print(p.stem, 'OK' if not text else ' / '.join(text))
    sys.exit(bad)


if __name__ == '__main__':
    command, args = (sys.argv[1] if len(sys.argv) > 1 else ''), sys.argv[2:]
    if command == 'check': check(args)
    elif command == 'plan' and not args: plan()
    elif command == 'play' and len(args) == 5: play(*args)
    elif command == 'judge' and len(args) == 2: judge(*args)
    elif command == 'report' and len(args) == 2: report(*args)
    else: sys.exit(__doc__)
