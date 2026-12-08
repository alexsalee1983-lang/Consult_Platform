import re,sys
def main_blocks(s):
    out=[]
    for m in re.finditer(r'<div class="main"',s):
        i=m.start();d=0
        for t in re.finditer(r'<div\b|</div>',s[i:]):
            d+= 1 if t.group()!='</div>' else -1
            if d==0: out.append(s[i:i+t.end()]);break
    return out
def style(s): return re.search(r"<style>(.*?)</style>",s,re.S).group(1)
