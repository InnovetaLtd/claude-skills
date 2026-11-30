"""Tests for the review pipeline:  python -m unittest test_review_pipeline   (stdlib; the phone page tests need Playwright)

surface_record's walk list and checklist page, and review_report's reading of the records. Recording
itself needs a browser and a running app; it is proved by a real run, not here."""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

import review_report
import surface_record

SCREENS = [
    {'slug': 'order', 'title': 'Order', 'setups': ['empty', 'typical', 'S22'], 'job': 'Log the order',
     'flow': [{'name': 'S22-held', 'setup': 'S22', 'sees': 'Acknowledge is refused',
               'steps': [{'shot': 'the order'}]}]},
    {'slug': 'ack', 'title': 'Acknowledgement', 'setups': ['empty', 'typical'], 'job': 'Issue the ack'},
]


DATA_TAG = '<script id="walk-data" type="application/json">'


class WalkListTests(unittest.TestCase):
    def test_flows_then_plan_then_stills_for_what_no_flow_covers(self):
        plan = [{'screen': 'ack', 'setup': 'empty', 'name': 'adhoc', 'sees': 's', 'steps': [{'shot': 'x'}]}]
        walks = surface_record.walks_for(SCREENS, plan, stills=True)
        self.assertEqual([w['key'] for w in walks],
                         ['order/S22-held', 'ack/adhoc', 'order/typical-desk', 'order/typical-phone',
                          'ack/typical-desk', 'ack/typical-phone'])
        self.assertEqual(walks[0]['viewport'], 'desk')
        self.assertEqual(walks[3]['viewport'], 'phone')

    def test_no_stills_unless_asked(self):
        self.assertEqual([w['key'] for w in surface_record.walks_for(SCREENS, [], stills=False)],
                         ['order/S22-held'])


class PageTests(unittest.TestCase):
    def manifest(self, digests, label=''):
        return {'walks': [{'key': 'order/S22-held', 'sees': 'Acknowledge is refused',
                           'shots': [{'file': f'{label}w001-{n}.jpg', 'caption': f'step {n}', 'sha256': d,
                                      'stopped': False} for n, d in enumerate(digests, 1)]}]}

    def page_data(self, html):
        return json.loads(html.split('<script id="walk-data" type="application/json">')[1].split('</script>')[0])

    def test_pictures_pair_with_their_before_and_identical_ones_say_so(self):
        walk = {'title': 'T <b>', 'checks': [{'n': 1, 'title': 'Held ack', 'walks': ['order/S22-held', 'order/gone']}]}
        html = surface_record.build_page(walk, self.manifest(['a', 'b', 'c']), self.manifest(['a', 'z'], 'before-'),
                                         {'w001-1.jpg': '/_blob/1', 'w001-2.jpg': '/_blob/2', 'w001-3.jpg': '/_blob/3',
                                          'before-w001-1.jpg': '/_blob/b1', 'before-w001-2.jpg': '/_blob/b2'})
        self.assertIn('<title>T &lt;b></title>', html)
        check = self.page_data(html)['checks'][0]
        self.assertEqual(check['see'], 'Acknowledge is refused')
        same, changed, new, missing = check['shots']
        self.assertTrue(same['same'])
        self.assertIsNone(same['before_url'])
        self.assertFalse(changed['same'])
        self.assertEqual(changed['before_url'], '/_blob/b2')
        self.assertEqual(changed['url'], '/_blob/2')
        self.assertFalse(new['same'])
        self.assertTrue(missing['stopped'])

    def test_a_script_close_in_the_data_cannot_end_the_page_script(self):
        walk = {'title': 'T', 'checks': [{'n': 1, 'title': '</script><script>alert(1)</script>'}]}
        html = surface_record.build_page(walk, {'walks': []})
        self.assertNotIn('</script><script>alert', html)


@unittest.skipUnless(importlib.util.find_spec('playwright'), 'needs Playwright')
class PhonePageTests(unittest.TestCase):
    """The page on a phone: one check at a time, one readable picture, and an answer that is kept."""

    DB = """window.__rows = {}; window.__subs = {};
      window.claude = {use: async () => ({
        collection: (c) => ({onSnapshot: (ok) => { window.__subs[c] = ok;
          ok({docs: [], metadata: {fromCache: false}}); }}),
        doc: (p) => ({onSnapshot: (ok) => ok({exists: false, metadata: {fromCache: false}}),
          set: async (v) => { if (window.__fail) throw new Error('no'); window.__rows[p] = v; }})})};"""

    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright
        cls.pw = sync_playwright().start()
        for channel in ({}, {'channel': 'msedge'}):
            try:
                cls.browser = cls.pw.chromium.launch(**channel)
                return
            except Exception:
                continue
        cls.pw.stop()
        raise unittest.SkipTest('no browser')

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def open(self, width=390, height=844, touch=True, hash_=''):
        from PIL import Image
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for name in ('a.jpg', 'b.jpg'):
            Image.new('RGB', (1280, 2000), 'white').save(Path(tmp.name) / name)
        shot = {'caption': 'the card', 'url': 'a.jpg', 'before_url': 'b.jpg', 'stopped': False,
                'boxes': [[0.5, 0.4, 0.7, 0.45], [0.01, 0.1, 0.02, 0.105]], 'before_boxes': []}
        walk = {'title': 'T', 'mode': 'desk', 'server': 'http://localhost:1', 'finding0': ['Blocks the deploy'],
                'checks': [{'n': 1, 'title': 'One', 'where': 'http://localhost:1/x/', 'found': ['A small letter']},
                           {'n': 2, 'title': 'Two', 'asks': [{'id': 'q1', 'q': 'Keep it?', 'recommend': 'keep'}]}]}
        walk['checks'] += [{'n': n, 'title': f'Check {n}', 'shapes': ['a data shape that runs on ' * 3]}
                           for n in range(3, 21)]
        # The shots go straight into the page's data: build_page fills them only from a manifest.
        head, rest = surface_record.build_page(walk, {'walks': []}).split(DATA_TAG)
        for check in walk['checks']:
            check['shots'] = [shot] if check['n'] == 1 else []
        page_file = Path(tmp.name) / 'p.html'
        page_file.write_text('<!doctype html><meta charset=utf8><meta name=viewport content="width=device-width,'
                             'initial-scale=1">' + head + DATA_TAG + json.dumps(walk)
                             + rest[rest.index('</script>'):], encoding='utf-8')
        ctx = self.browser.new_context(viewport={'width': width, 'height': height}, has_touch=touch, is_mobile=touch)
        self.addCleanup(ctx.close)
        page = ctx.new_page()
        page.route('**/fonts.g*/**', lambda r: r.abort())
        self.errors = []
        page.on('pageerror', lambda e: self.errors.append(str(e)))
        page.add_init_script(self.DB)
        page.goto(page_file.as_uri() + hash_)
        self.addCleanup(lambda: self.assertEqual(self.errors, []))
        return page

    def test_one_check_at_a_time_and_no_sideways_scroll(self):
        page = self.open()
        self.assertTrue(page.is_visible('#zero'))
        self.assertFalse(page.is_visible('#c1'))
        page.click('#next')
        page.wait_for_selector('#c1', state='visible')
        self.assertFalse(page.is_visible('#c2'))
        self.assertFalse(page.is_visible('#zero'))
        self.assertFalse(page.is_visible('#c1 .where'), 'a phone cannot open the dev server')
        self.assertTrue(page.is_visible('#c1 .prep'))
        for n in (1, 2, 3, 20):
            page.evaluate(f"location.hash = 'c{n}'")
            page.wait_for_selector(f'#c{n}', state='visible')
            self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'), 390, f'check {n}')
            self.assertTrue(page.locator('#strip [aria-current]').evaluate(
                'a => { const r = a.getBoundingClientRect(); return r.left >= 0 && r.right <= 390 }'), f'strip {n}')
            nxt = page.locator('#next').bounding_box()
            self.assertLessEqual(nxt['x'] + nxt['width'], 390)

    def test_upright_shows_one_cropped_picture_with_a_switch(self):
        page = self.open(hash_='#c1')
        page.wait_for_selector('#c1 .now .cropped')
        self.assertFalse(page.is_visible('#c1 .was'))
        img = page.locator('#c1 .now img').bounding_box()
        frame = page.locator('#c1 .now .frame').bounding_box()
        self.assertGreater(img['width'], 2 * frame['width'])
        mark = page.locator('#c1 .now .mark').first.bounding_box()
        self.assertGreaterEqual(mark['x'], frame['x'])
        self.assertLessEqual(mark['x'] + mark['width'], frame['x'] + frame['width'])
        self.assertGreaterEqual(mark['y'], frame['y'])
        self.assertLessEqual(mark['y'] + mark['height'], frame['y'] + frame['height'])
        page.click('#c1 .switch button:has-text("Before")')
        page.wait_for_selector('#c1 .was .cropped')
        self.assertFalse(page.is_visible('#c1 .now'))

    def test_a_tap_opens_the_whole_screen_and_it_zooms_and_closes(self):
        page = self.open(hash_='#c1')
        page.wait_for_selector('#c1 .now .cropped')
        page.tap('#c1 .now .frame')
        page.wait_for_function("parseFloat(document.querySelector('#pan img').style.width) > 900")
        before = page.locator('#pan img').bounding_box()['width']
        page.click('#v-in')
        self.assertGreater(page.locator('#pan img').bounding_box()['width'], before)
        page.click('#v-swap')
        page.wait_for_function("document.querySelector('#pan img').src.endsWith('b.jpg')")
        page.click('#v-close')
        self.assertFalse(page.is_visible('#pan'))

    def test_an_answer_is_saved_beside_claudes_note_never_over_it(self):
        page = self.open(hash_='#c1')
        page.fill('#c1 textarea', 'too small')
        page.click('#c1 [data-verdict=work]')
        page.wait_for_function("document.querySelector('#c1 .saved').textContent === 'Saved'")
        row = page.evaluate("window.__rows['answers/c1']")
        self.assertEqual((row['verdict'], row['text'], row['about']), ('work', 'too small', 'open'))
        self.assertEqual(list(page.evaluate('window.__rows')), ['answers/c1'])
        page.evaluate("window.__subs.checks({docs: [{data: () => ({n: 1, state: 'fixed', note: 'bigger'})}],"
                      " metadata: {fromCache: false}})")
        self.assertIn('Fixed: re-check', page.inner_text('#c1 .verdict'))
        self.assertIn('too small', page.inner_text('#c1 .verdict'))
        page.click('#c1 [data-verdict=ok]')
        self.assertIn('You: OK', page.inner_text('#c1 .verdict'))

    def test_a_note_arriving_does_not_touch_one_being_typed(self):
        page = self.open(hash_='#c1')
        page.focus('#c1 textarea')
        page.keyboard.type('half a no')
        page.evaluate("window.__subs.checks({docs: [{data: () => ({n: 2, state: 'ok'})}],"
                      " metadata: {fromCache: false}})")
        page.keyboard.type('te')
        self.assertEqual(page.input_value('#c1 textarea'), 'half a note')

    def test_a_failed_save_says_so_and_keeps_the_words(self):
        page = self.open(hash_='#c1')
        page.evaluate('window.__fail = true')
        page.fill('#c1 textarea', 'kept')
        page.click('#c1 [data-verdict=question]')
        page.wait_for_function("document.querySelector('#c1 .saved').textContent.startsWith('Not saved')")
        self.assertEqual(page.input_value('#c1 textarea'), 'kept')

    def test_a_decision_is_chosen_on_its_check(self):
        page = self.open(hash_='#c2')
        page.click('#c2 .choices button:has-text("Change")')
        page.wait_for_function("(window.__rows['answers/c2'] || {}).choices")
        self.assertEqual(page.evaluate("window.__rows['answers/c2'].choices"), {'q1': 'Change'})

    def test_held_sideways_keeps_the_pair_side_by_side(self):
        page = self.open(width=844, height=390, hash_='#c1')
        self.assertTrue(page.is_visible('#c1 .was'))
        self.assertTrue(page.is_visible('#c1 .now'))
        self.assertTrue(page.is_visible('#next'))

    def test_a_desk_keeps_the_plain_list(self):
        page = self.open(width=1280, height=900, touch=False)
        for shown in ('#c1', '#c2', '#zero', '#c1 .where', '#c1 .was', '#c1 .now', '#c2 .ask'):
            self.assertTrue(page.is_visible(shown), shown)
        for hidden in ('nav.foot', '#c1 .answer', '#c1 .switch', '#c2 .choices', 'a.start'):
            self.assertFalse(page.is_visible(hidden), hidden)


class MarkTests(unittest.TestCase):
    """The diff aligns rows like a text diff, so only what changed is boxed, never the page below it."""

    def page(self, bands, width=200):
        from PIL import Image, ImageDraw
        img = Image.new('RGB', (width, sum(h for h, _ in bands)), 'white')
        draw, y = ImageDraw.Draw(img), 0
        for height, colour in bands:
            if colour:
                draw.rectangle((20, y + 2, 120, y + height - 3), fill=colour)
            y += height
        return img

    def setUp(self):
        try:
            import PIL  # noqa: F401
        except ImportError:
            self.skipTest('Pillow is not installed')

    def test_an_inserted_band_is_boxed_and_the_shifted_page_below_is_not(self):
        before = self.page([(40, 'navy'), (40, 'teal'), (40, 'olive')])
        after = self.page([(40, 'navy'), (30, 'red'), (40, 'teal'), (40, 'olive')])
        on_after, on_before = surface_record.changed_boxes(after, before)
        self.assertEqual(len(on_after), 1)
        x0, y0, x1, y1, kind = on_after[0]
        self.assertEqual(kind, 'changed')
        self.assertTrue(36 <= y0 <= 42 and 67 <= y1 < 72, on_after)   # the red block (42-67), not the teal shifted to 72
        self.assertTrue(18 <= x0 <= 22 and 118 <= x1 <= 122, on_after)
        self.assertEqual(on_before, [])

    def test_a_change_in_place_is_boxed_on_both_and_a_removal_on_the_before(self):
        before = self.page([(40, 'navy'), (40, 'teal'), (40, 'olive')])
        changed = self.page([(40, 'navy'), (40, 'maroon'), (40, 'olive')])
        on_after, on_before = surface_record.changed_boxes(changed, before)
        self.assertEqual([b[1:4:2] for b in on_after], [b[1:4:2] for b in on_before])
        removed = self.page([(40, 'navy'), (40, 'olive')])
        on_after, on_before = surface_record.changed_boxes(removed, before)
        self.assertEqual(on_after, [])
        self.assertEqual(len(on_before), 1)

    def test_an_icon_moved_a_pixel_is_not_a_change_but_new_text_beside_it_is(self):
        from PIL import ImageDraw
        before = self.page([(40, 'navy'), (40, None), (40, 'olive')])
        after = self.page([(40, 'navy'), (40, None), (40, 'olive')])
        ImageDraw.Draw(before).ellipse((150, 50, 160, 60), fill='black')       # the icon...
        ImageDraw.Draw(after).ellipse((151, 51, 161, 61), fill='black')        # ...re-drawn a pixel off
        self.assertEqual(surface_record.changed_boxes(after, before), ([], []))
        ImageDraw.Draw(after).rectangle((20, 45, 60, 70), fill='red')         # and something really new
        on_after, on_before = surface_record.changed_boxes(after, before)
        self.assertEqual(len(on_after), 1)
        self.assertLess(on_after[0][2], 100)          # the box is the new block, not the icon
        self.assertEqual(on_before, [])               # where the before has nothing, nothing is boxed

    def test_a_column_slid_sideways_is_moved_not_changed(self):
        from PIL import ImageDraw
        before = self.page([(40, 'navy'), (40, None), (40, 'olive')], width=300)
        after = self.page([(40, 'navy'), (40, None), (40, 'olive')], width=300)
        ImageDraw.Draw(before).rectangle((150, 50, 170, 70), fill='black')
        ImageDraw.Draw(before).ellipse((154, 54, 166, 66), fill='white')       # a value in its column...
        ImageDraw.Draw(after).rectangle((190, 50, 210, 70), fill='black')
        ImageDraw.Draw(after).ellipse((194, 54, 206, 66), fill='white')        # ...the column now 40px right
        on_after, on_before = surface_record.changed_boxes(after, before)
        self.assertEqual([b[4] for b in on_after], ['moved'])
        self.assertEqual([b[4] for b in on_before], ['moved'])

    def test_mark_writes_clean_views_and_keeps_the_boxes_as_fractions(self):
        import hashlib
        base = Path(tempfile.mkdtemp())
        for label, img in (('after', self.page([(40, 'navy'), (30, 'red'), (40, 'teal')])),
                           ('before', self.page([(40, 'navy'), (40, 'teal')]))):
            (base / label).mkdir()
            name = f'{label}-w001-1.png'
            img.save(base / label / name)
            digest = hashlib.sha256((base / label / name).read_bytes()).hexdigest()
            (base / label / 'manifest.json').write_text(json.dumps({'walks': [{'key': 'k', 'shots': [
                {'file': name, 'caption': 'c', 'sha256': digest, 'stopped': False}]}]}))
        surface_record.mark(base / 'after', base / 'before')
        shot = json.loads((base / 'after' / 'manifest.json').read_text())['walks'][0]['shots'][0]
        self.assertEqual(shot['view'], 'after-w001-1.jpg')
        self.assertEqual(shot['changes'], 1)
        x0, y0, x1, y1 = shot['boxes'][0][:4]
        self.assertTrue(0 < x0 < x1 <= 1 and 0.3 < y0 < y1 < 0.7, shot['boxes'])
        from PIL import Image
        view = Image.open(base / 'after' / 'after-w001-1.jpg').convert('RGB')
        self.assertGreater(sum(view.getpixel((160, 55))), 740)   # inside the box's area, still white: nothing drawn in


class ReportTests(unittest.TestCase):
    def test_the_leak_where_it_leaks_what_repeats_and_what_waits(self):
        app = Path(tempfile.mkdtemp())
        (app / 'records').mkdir()
        (app / 'surface-review.toml').write_text('registry = "screens.toml"\nrecords = "records"\n')
        entry = ('+++\n[[entry]]\nkind = "review"\ndate = "2026-11-01"\n'
                 '[[entry.finding]]\nid = "1"\nseverity = "minor"\noutcome = "fixed"\nrow = 5\n'
                 '[[entry]]\nkind = "walkthrough"\ndate = "2026-11-08"\n'
                 '[[entry.finding]]\nid = "w1"\nseverity = "moderate"\noutcome = "open"\ndoc = "d"\n'
                 'caught_by = "review"\nrow = 5\nwhat = "{what}"\n'
                 '[[entry.finding]]\nid = "w2"\nseverity = "minor"\noutcome = "parked"\ncaught_by = "taste"\n+++\n')
        (app / 'records' / 'order.md').write_text(entry.replace('{what}', 'act where you see it'))
        (app / 'records' / 'ack.md').write_text(entry.replace('{what}', 'a trip off the page'))
        (app / 'records' / '_unregistered.txt').write_text('')
        result = review_report.report(review_report.findings(app))
        self.assertEqual(result['leak'], {'2026-11-08': {'not taste': 2, 'taste': 2}})
        self.assertEqual(result['caught_by'], {'review': 2, 'taste': 2})
        self.assertEqual(result['promote'], {'checklist row 5': ['ack', 'order']})
        self.assertEqual(len(result['waiting']), 2)
        self.assertEqual(review_report.report(review_report.findings(app), since='2026-11-09')['leak'], {})


if __name__ == '__main__':
    unittest.main()
