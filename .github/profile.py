from datetime import date, timedelta
import json, subprocess
from pathlib import Path
from html import escape

def query(q):
    return json.loads(subprocess.check_output(['gh','api','graphql','-f','query='+q]))['data']['user']

def collect():
    end = date.today() - timedelta(days=1)
    start = end - timedelta(days=363)
    q = '''query {user(login:"kazuma11121125"){
      contributionsCollection(from:"STARTT00:00:00Z",to:"ENDT23:59:59Z"){
        totalCommitContributions restrictedContributionsCount
        contributionCalendar {weeks {contributionDays {date contributionCount}}}
      }
    }}'''
    user = query(q.replace('START',str(start)).replace('END',str(end)))
    activity = user['contributionsCollection']
    days = {d['date']:d['contributionCount'] for w in activity['contributionCalendar']['weeks'] for d in w['contributionDays']}
    values = [days[str(start+timedelta(days=i))] for i in range(364)]
    return start,end,activity['totalCommitContributions'],activity['restrictedContributionsCount'],values

def draw(start,end,commits,restricted,values):
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 350" font-family="monospace" fill="#222422">',
           '<rect width="1000" height="350" fill="#f5f5f1"/>']
    def label(x,y,s,size=18,attrs=''):
        svg.append(f'<text x="{x}" y="{y}" font-size="{size}" {attrs}>{escape(str(s))}</text>')
    label(36,43,'01 — ACTIVITY',21)
    label(964,43,f'{start:%Y.%m.%d} — {end:%Y.%m.%d}',18,'text-anchor="end"')
    for i,(n,title) in enumerate([(sum(values),'CONTRIBUTIONS'),(sum(v>0 for v in values),'ACTIVE DAYS'),(commits,'PUBLIC COMMITS')]):
        x=36+320*i
        label(x,113,f'{n:,}',54,'font-weight="bold"')
        label(x,143,title)
    for i,v in enumerate(values):
        color=['#e2e3de','#e9c0aa','#ed986c','#ea6029','#a4310c'][sum(v>=t for t in (1,4,9,16))]
        svg.append(f'<rect x="{36+i//7*17.9:.1f}" y="{170+i%7*15}" width="15" height="12" rx="2" fill="{color}"/>')
    label(36,321,f'Includes {restricted:,} private contributions' if restricted else 'Public activity',18)
    label(964,321,'52 WEEKS',18,'text-anchor="end"')
    return '\n'.join(svg+['</svg>'])

if __name__=='__main__':
    Path('assets').mkdir(exist_ok=True)
    Path('assets/activity.svg').write_text(draw(*collect()))
