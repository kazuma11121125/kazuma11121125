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
    weeks = [sum(values[i:i+7]) for i in range(0,364,7)]
    peak = max(1,max(weeks))
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 568" font-family="Helvetica Neue,Arial,sans-serif" fill="#191a1c">',
           '<style>@media (prefers-color-scheme:dark){svg{fill:#f0f0ef}rect{fill:#101114}.bar{stroke:#f0f0ef}tspan,.muted{fill:#b5b5b7}.rule{stroke:#393a3d}}</style>',
           f'<title>kazuma1112 · {start} – {end} · {sum(values)} contributions ({restricted} private) · {commits} public commits</title>',
           '<rect width="1000" height="568" fill="#fafaf9"/>',
           Path(__file__).with_name('wordmark.svg').read_text()]
    def label(x,y,s,size,attrs=''):
        svg.append(f'<text x="{x}" y="{y}" font-size="{size}" {attrs}>{escape(str(s))}</text>')
    label(554,101,'1112',34,'letter-spacing="-2"')
    label(948,192,'OITA, JP',18,'text-anchor="end" letter-spacing="3"')
    label(52,278,'Contributions',22)
    label(948,278,'52 weeks',21,'text-anchor="end" class="muted" fill="#626369"')
    for i,v in enumerate(weeks):
        x = 56+i*888/51
        h = max(2,95*v/peak)
        svg.append(f'<path d="M{x:.2f} 391v-{h:.2f}" class="bar" stroke="#191a1c" stroke-width="8"><title>{v} contributions</title></path>')
    for x,n,title in [(52,sum(values),'total'),(338,restricted,'private'),(626,commits,'public commits')]:
        svg.append(f'<text x="{x}" y="457" font-size="43" letter-spacing="-1.8">{n:,}<tspan dx="12" font-size="22" letter-spacing="0" fill="#57595c">{title}</tspan></text>')
    svg.append('<path d="M52 490H948" class="rule" stroke="#cacbcc"/>')
    for i,name in enumerate(['C++','C','Python','Kotlin','TypeScript']):
        label([52,264,465,680,948][i],539,name,26,'text-anchor="'+['start','middle','middle','middle','end'][i]+'"')
    return '\n'.join(svg+['</svg>'])

if __name__=='__main__':
    Path('assets').mkdir(exist_ok=True)
    Path('assets/activity.svg').write_text(draw(*collect()))
