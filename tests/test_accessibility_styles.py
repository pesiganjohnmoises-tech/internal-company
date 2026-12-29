"""Accessibility regression checks for contrast and error announcements."""
import re, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def lum(h):
    h=h.lstrip('#'); vals=[int(h[i:i+2],16)/255 for i in (0,2,4)]
    vals=[v/12.92 if v<=0.04045 else ((v+0.055)/1.055)**2.4 for v in vals]
    return 0.2126*vals[0]+0.7152*vals[1]+0.0722*vals[2]

def ratio(a,b):
    x,y=lum(a),lum(b); return (max(x,y)+0.05)/(min(x,y)+0.05)

class AccessibilityStylesTest(unittest.TestCase):
    def test_brand_text_on_tinted_background_uses_accessible_color(self):
        css=(ROOT/'static/css/style.css').read_text(encoding='utf-8')
        violations=[]
        for selectors,body in re.findall(r'([^{}]+)\{([^{}]*)\}',css):
            if 'background:var(--brand-50)' in body and re.search(r'(?:^|;)color:var\(--brand\)(?:;|$)',body):
                violations.append(selectors.strip())
        self.assertEqual(violations,[])

    def test_brand_600_on_brand_50_passes_aa_in_both_themes(self):
        self.assertGreaterEqual(ratio('#066b65','#ebf6f4'),4.5)
        self.assertGreaterEqual(ratio('#90e7da','#173c3a'),4.5)

    def test_errors_are_alerts_and_receive_focus(self):
        base=(ROOT/'templates/base.html').read_text(encoding='utf-8')
        js=(ROOT/'static/js/app.js').read_text(encoding='utf-8')
        self.assertIn("role=\"{{'alert' if category=='error' else 'status'}}\"",base)
        self.assertIn('data-error-summary',base)
        self.assertIn('data-error-summary',js)

if __name__=='__main__': unittest.main()
