import time
import unittest

from miga import passages as p
from miga.extract import extract

LONG = " ".join(f"The perceptron number {i} was shown in Buffalo by its author, and nobody present forgot it." for i in range(60))


class Split(unittest.TestCase):
    def test_long_paragraphs_break_between_sentences(self):
        for text, ends in ((LONG, "."), ("".join(f"第{i}台感知器在布法罗展出，在场的人都没有忘记。" for i in range(60)), "。")):
            pieces = p.split(text)
            self.assertGreater(len(pieces), 2)
            self.assertTrue(all(q.text.strip().endswith(ends) and len(q.text) <= p.SIZE + 1 for q in pieces), [q.text[-20:] for q in pieces])
            self.assertEqual("".join(q.body for q in pieces), text + "\n")      # nothing lost or added

    def test_without_sentences_it_breaks_between_words(self):
        self.assertTrue(all(q.text.split()[-1] == "perceptron" for q in p.split("perceptron " * 300)))
        self.assertEqual("".join(q.body for q in p.split("x" * 1000)), "x" * 1000 + "\n")

    def test_a_page_made_to_be_slow_is_not(self):
        t = time.process_time()
        self.assertEqual([q.body for q in p.split("| a  |b |\n|" + " " * 50_000 + "x\n|--|:-: |  ")], ["|a|b|\n|x\n"])
        self.assertFalse([q for q in p.split("# " + "word " * 40_000 + "\n" + LONG) if q.heading])
        self.assertLess(time.process_time() - t, 2)

    def test_a_heading_that_repeats_the_title_is_left_out(self):
        self.assertEqual([q.text for q in p.split("# Perceptron\nA machine.\n## History\nMade in 1957.", "Perceptron")],
                         ["A machine.\n", "History\nMade in 1957.\n"])


class Best(unittest.TestCase):
    def test_passages_that_follow_one_another_come_back_as_they_were(self):
        code = "## Code\n" + "\n".join(f"def step_{i}(x):\n    return x[{i}] * 2    # perceptron" for i in range(30))
        self.assertEqual(p.best("perceptron", [("", code)], 9000), [["Code\n" + code.split("\n", 1)[1]]])

    def test_a_clear_answer_does_not_bring_the_rest(self):
        pages = [("", "## Origin\nThe perceptron was introduced by Rosenblatt in 1957."), ("", "\n".join(f"## S{i}\nThe museum in {i} opens daily." for i in range(20)))]
        query = "who introduced the perceptron in the museum"
        self.assertEqual(p.best(query, pages, 120, weak=0.5), [["Origin\nThe perceptron was introduced by Rosenblatt in 1957."], []])
        self.assertEqual(len(p.best(query, pages, 120)[1]), 1)                  # there was room for one more
        self.assertGreater(len(p.best(query, pages, 2000, weak=0.5)[1]), 5)     # the first half is for whatever comes next, clear or not

    def test_what_another_page_already_says_is_left_out_unless_a_figure_changes(self):
        fact = "The perceptron was shown to the press in Buffalo in July 1958 and weighed {} kilos in all, its author said."
        pages = [("", fact.format(5000)), ("", "Yes! " + fact.format(5000)), ("", fact.format(4900))]
        self.assertEqual([len(t) for t in p.best("perceptron weight kilos", pages, 5000)], [1, 0, 1])

    def test_a_word_is_found_with_another_ending_or_almost_the_same_in_another_language(self):
        filler = "\n".join(f"## S{i}\nThe museum in {i} opens daily." for i in range(20))
        for query, answer in (("how do refrigerators cool", "A refrigerator is cooled by a gas that evaporates."), ("hipertensión arterial", "Hypertension is a high pressure in the arteries."),
                              ("photosynthesis in bacteria", "Algunas bacterias también hacen la fotosíntesis."), ("dosis de paracetamol", "Dosage of acetaminophen (paracetamol): 500 mg.")):
            with self.subTest(query):
                self.assertEqual(p.best(query, [("", f"{filler}\n## Answer\n{answer}")], 60), [[f"Answer\n{answer}"]])

    def test_the_whole_word_comes_before_a_part_of_it(self):
        page = "\n".join(["## A\nThe catalogue of the cathedral, by category.", "## B\nA cat sleeps most of the day."])
        self.assertEqual(p.best("cat", [("", page)], 20), [["B\nA cat sleeps most of the day."]])

    def test_languages_without_spaces(self):
        page = "\n".join(["## 长江\n长江是公认的大河，里面有很多鱼，全年通航。", "## 黄河\n黄河全长5464公里。", "## 渭河\n河里的水很长时间都是黄色的。"])
        self.assertEqual(p.best("黄河 全长 公里", [("", page)], 5000, weak=0.5), [["黄河\n黄河全长5464公里。"]])
        self.assertIn("ราคา", p.best("ราคาทอง", [("", "วันนี้ราคาทองขึ้น\n## x\nอากาศดี")], 500, weak=0.5)[0][0])
        self.assertEqual((p.cost("abc"), p.cost("黄河abc"), p.cost("Café")), (3, 7, 4))

    def test_the_start_of_the_page_comes_along_only_if_something_matches(self):
        page = "Natsume Soseki (1867 - 1916) was a novelist.\n## Works\n" + LONG
        self.assertIn("1916", p.best("perceptron", [("", page)], 2000, start=True)[0][0])
        self.assertEqual(p.best("zeppelin", [("", page)], 2000, start=True), [[]])
        self.assertEqual(p.best("zeppelin", [("", "")], 2000, start=True), [[]])


class AsWritten(unittest.TestCase):
    """What Markdown escaping and wikis add to a page does not reach the agent; code and formulas are not touched."""

    def read(self, body):
        filler = "".join(f"<p>Paragraph {i} is only here so that the extractor takes the page for an article and keeps it.</p>" for i in range(5))
        return extract(f"<html><body><article><h1>T</h1>{filler}{body}{filler}</article></body></html>".encode(), "text/html", "https://x.test/")["text"]

    def test_names_and_brackets(self):
        self.assertIn("Set my_table[0] * 2 ~ a_b_c for $5 and my_var for $6.", self.read("<p>Set my_table[0] * 2 ~ a_b_c for $5 and my_var for $6.</p>"))

    def test_code_and_formulas(self):
        text = self.read("<pre><code>grep '\\[edit\\]' a\\_b |  | c\nnext_line[0]</code></pre><p>Then $\\frac{a\\_b}{c_1} < 2$ holds, as <code>\\_a\\*</code> does.</p>".replace("< 2", "&lt; 2"))
        for exact in (r"grep '\[edit\]' a\_b |  | c", r"$\frac{a\_b}{c_1} < 2$", r"`\_a\*`"):
            self.assertIn(exact, text)

    def test_wiki_marks_and_exponents(self):
        text = self.read("<h2>History</h2><p>[edit]</p><p>It took 10<sup>20</sup> steps<sup>[12]</sup> in all, they said, and then it stopped.</p>")
        self.assertIn("10<sup>20</sup> steps[12] in all", text)
        self.assertNotIn("[edit]", text)

    def test_table_cells(self):
        text = self.read("<table><tr><th>Year</th><th>Won</th><th>Lost</th></tr><tr><td>1957</td><td></td><td>3</td></tr></table>")
        self.assertIn("| Year | Won | Lost |\n", text)
        self.assertRegex(text, r"\| 1957 \| ?\| 3 \|\n")


if __name__ == "__main__":
    unittest.main()
