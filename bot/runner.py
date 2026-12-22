#!/usr/bin/env python3
"""Scheduled FYSC live runner: auto-best counter, boost counter, and subcount webhook."""
from __future__ import annotations
import json, os, re, sys, time, urllib.request, urllib.error
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import youtube_macro as ym

STATE_PATH = Path(os.getenv('STATE_FILE', 'state/fysc_state.json'))
DURATION_SECONDS = min(359.0 * 60, max(60.0, float(os.getenv('DURATION_MINUTES', '359')) * 60))
SEND_INTERVAL = max(1.2, float(os.getenv('INTERVAL_SECONDS', '1.2')))
BOOST_INTERVAL = 260.0
SUBCOUNT_INTERVAL = 1800.0
CHAT_POLL_INTERVAL = 4.0


def load_state() -> dict[str, Any]:
    if STATE_PATH.exists():
        try:
            data = json.loads(STATE_PATH.read_text(encoding='utf-8'))
            if isinstance(data, dict): return data
        except Exception: pass
    return {'main_count': 0, 'boost_count': 0, 'subcount_history': [], 'last_subcount_request': 0}


def save_state(state: dict[str, Any]) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_PATH.with_suffix('.tmp')
    tmp.write_text(json.dumps(state, indent=2), encoding='utf-8')
    tmp.replace(STATE_PATH)


def walk(obj: Any):
    if isinstance(obj, dict):
        yield obj
        for v in obj.values(): yield from walk(v)
    elif isinstance(obj, list):
        for v in obj: yield from walk(v)


def text_from_runs(obj: Any) -> str:
    out=[]
    for node in walk(obj):
        runs = node.get('runs') if isinstance(node, dict) else None
        if isinstance(runs, list):
            for r in runs:
                if isinstance(r, dict) and isinstance(r.get('text'), str): out.append(r['text'])
    return ' '.join(out)


def chat_poll(bot: ym.YouTubeMacro, continuation: str) -> tuple[str, list[tuple[str,str]]]:
    data = bot.innertube('live_chat/get_live_chat', {'continuation': continuation}, authed=False)
    cont = continuation
    found=[]
    for node in walk(data):
        nxt = node.get('continuation')
        if isinstance(nxt, str) and len(nxt) > 20: cont = nxt
        renderer = node.get('liveChatTextMessageRenderer')
        if isinstance(renderer, dict):
            author = ((renderer.get('authorName') or {}).get('simpleText') or '')
            msg = text_from_runs(renderer.get('message') or {})
            if msg: found.append((author, msg))
    return cont, found


def post_discord(webhook: str, content: str) -> None:
    if not webhook: return
    payload = json.dumps({'content': content[:1900]}).encode()
    req = urllib.request.Request(webhook, data=payload, headers={'Content-Type':'application/json'}, method='POST')
    with urllib.request.urlopen(req, timeout=20) as resp:
        if resp.status >= 300: raise RuntimeError(f'Discord webhook HTTP {resp.status}')


def parse_count(message: str) -> int | None:
    m = re.search(r'your\s+subcount\s*:\s*([\d,]+)', message, re.I)
    if not m: return None
    try: return int(m.group(1).replace(',', ''))
    except ValueError: return None


def fmt(n: int) -> str: return f'{n:,}'


def report_subcount(state: dict[str, Any], value: int, webhook: str) -> None:
    now = time.time()
    hist = state.setdefault('subcount_history', [])
    hist.append({'ts': now, 'value': value})
    hist[:] = [p for p in hist if now - float(p['ts']) <= 48*3600]
    prev30 = next((p for p in reversed(hist[:-1]) if now-float(p['ts']) >= 25*60), None)
    prev1h = next((p for p in reversed(hist[:-1]) if now-float(p['ts']) >= 55*60), None)
    lines = ['**[📊] Subcount (30 min)**', '**Now**', fmt(value)]
    if prev30:
        delta = value - int(prev30['value']); pct = (delta / int(prev30['value']) * 100) if prev30['value'] else 0
        hours = (now-float(prev30['ts']))/3600
        rate = int(delta/hours) if hours else 0
        lines += ['**Previous (30 min ago)**', fmt(int(prev30['value'])), '**Change (Previous)**', f'{delta:+,} ({pct:.3f}%) ~{rate:,}/h']
    if prev1h:
        delta = value - int(prev1h['value']); pct = (delta / int(prev1h['value']) * 100) if prev1h['value'] else 0
        hours = (now-float(prev1h['ts']))/3600
        rate = int(delta/hours) if hours else 0
        age = (now-float(prev1h['ts']))/3600
        lines += [f'**1h ({age:.1f} h ago)**', fmt(int(prev1h['value'])), '**Change (1h)**', f'{delta:+,} ({pct:.3f}%) ~{rate:,}/h']
    account = os.getenv('YOUTUBE_ACCOUNT_LABEL', '@your-channel')
    stamp = datetime.now().astimezone().strftime('%d/%m/%Y, %H:%M')
    lines.append(f'**Account 1 ({account})•{stamp}**')
    message='\n'.join(lines)
    print(message, flush=True)
    post_discord(webhook, message)


def main() -> int:
    video = os.getenv('YOUTUBE_VIDEO','').strip(); channel=os.getenv('YOUTUBE_CHANNEL','').strip()
    cookies=os.getenv('YOUTUBE_COOKIES','').strip(); webhook=os.getenv('DISCORD_WEBHOOK_URL','').strip()
    if not video and not channel: raise SystemExit('Set YOUTUBE_VIDEO or YOUTUBE_CHANNEL')
    if not cookies: raise SystemExit('Set YOUTUBE_COOKIES repository secret')
    ym.pick_sapisid(ym.parse_cookie_header(cookies))
    state=load_state(); bot=ym.YouTubeMacro(cookie_header=cookies)
    video_id, channel_id, html=bot.resolve_ids(video, channel)
    continuation=ym.extract_live_chat_continuation(html)
    if not continuation: raise SystemExit('Could not find live chat continuation; verify the live is active and chat is enabled')
    cmd_map=ym._load_effective_command_map(); started=time.monotonic(); end=started+DURATION_SECONDS
    next_boost=started+BOOST_INTERVAL; next_sub=started+SUBCOUNT_INTERVAL; next_poll=started
    print(f'Connected video={video_id}; auto-best; interval={SEND_INTERVAL}s; duration={DURATION_SECONDS/60:.1f}m; persisted main={state["main_count"]}, boost={state["boost_count"]}', flush=True)
    pending_subcount=False; seen=set(); last_slot=None
    while time.monotonic() < end:
        now=time.monotonic()
        if now >= next_poll:
            try:
                continuation, messages=chat_poll(bot, continuation)
                for author,msg in messages:
                    key=(author,msg)
                    if key in seen: continue
                    seen.add(key)
                    if len(seen)>500: seen.clear()
                    if pending_subcount and 'nightbot' in author.lower():
                        value=parse_count(msg)
                        if value is not None:
                            report_subcount(state,value,webhook); pending_subcount=False; save_state(state)
            except Exception as exc: print(f'Chat poll warning: {exc}', flush=True)
            next_poll=now+CHAT_POLL_INTERVAL
        if now >= next_sub:
            state['last_subcount_request']=time.time()
            try:
                bot.send_message(channel_id,video_id,'!subcount')
                print('Requested !subcount',flush=True); pending_subcount=True
            except Exception as exc: print(f'!subcount send warning: {exc}',flush=True)
            next_sub=now+SUBCOUNT_INTERVAL
            save_state(state)
        if now >= next_boost:
            state['boost_count']=int(state.get('boost_count',0))+1
            cmd=f'!boost {state["boost_count"]}'
            try: bot.send_message(channel_id,video_id,cmd); print(f'Sent boost #{state["boost_count"]}',flush=True)
            except Exception as exc: print(f'Boost send warning: {exc}',flush=True)
            next_boost=now+BOOST_INTERVAL; save_state(state)
        try:
            slot,best=ym.get_best_command(macro_mode=os.getenv('MACRO_MODE','false').lower() in {'1','true','yes'},cmd_map=cmd_map,api_base=os.getenv('FYSC_API_BASE',''),strict_api=os.getenv('STRICT_API','').lower() in {'1','true','yes'})
            if slot != last_slot:
                last_slot=slot; print(f'Auto-best: {best["chat_cmd"]} ({best["label"]}, +{best["value"]:,})',flush=True)
            state['main_count']=int(state.get('main_count',0))+1
            cmd=f'{best["chat_cmd"]} {state["main_count"]}'
            bot.send_message(channel_id,video_id,cmd)
            if state['main_count'] % 50 == 0: save_state(state)
        except Exception as exc: print(f'Auto-best send warning: {exc}',flush=True)
        time.sleep(min(SEND_INTERVAL,max(0,end-time.monotonic())))
    save_state(state)
    print(f'Cycle complete. main={state["main_count"]}; boost={state["boost_count"]}',flush=True)
    return 0

if __name__=='__main__': sys.exit(main())
