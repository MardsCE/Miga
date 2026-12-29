# Changes

## 0.6.1 (28 December 2026)
Searches work after the computer sleeps, and come back a little sooner. **To update,** run again the command you installed it with.

**Corrected**
- After the computer slept, or changed network, searches could take 11 to 23 seconds and bring nothing, one after another, because the connections to the engines were dead and Miga went on
  using them. Now it opens new ones, and that first search takes as long as any other. It was so since 0.3.0. With Docker it can still happen.
- With a busy disk and little memory to spare, a search after a minute of rest could come back without any page read: 5 of the 60 in our comparison with wigolo. Now it happens once at most,
  and in exchange Miga keeps 45 MB for 15 minutes more on those computers. Not on Windows, where there is nothing to keep.
- With `miga browser on`, if the browser closed in the middle of a page, Miga could take 12 seconds to say so, and give another reason. Now it tells at once, and why.

**Faster**
- A search that reads pages takes 1.5 seconds instead of 1.6, and 9 of 10 less than 1.9 instead of 2.1: with two pages in, it only waits for those that have begun to arrive. In 40 recorded
  searches, three times each, the answers were the same.
- The first search after some minutes without any takes 0.4 seconds less, because the connections to the engines are kept for 15 minutes instead of 2.

## 0.6.0 (27 December 2026)
It can read the pages that need JavaScript, if you ask it to. **To update,** run again the command you installed it with.

**New**
- `miga browser on`: the pages that come empty until their JavaScript runs are drawn with the Chrome, Edge or Brave that you already have. Of 80 pages of that kind, what they are about
  arrived in 51 instead of 15. It is **off until you ask**, because it runs the code of the pages, it takes some 6 seconds for each one, up to 12, and 300 to 600 MB while it does. Searches do
  not use it. Not available in Docker. [What it can touch, and what it cannot](docs/how-it-works.md#pages-drawn-by-a-browser).

**Corrected**
- An address whose page is named after the `#`, as in `example.com/#/guide`, is told apart from the rest of its site. All of them passed for the same page.
- The text that a page keeps in its components (declarative shadow DOM) is read, also without a browser.
- It does not connect to ports that are not for web pages, such as those of mail or SSH, like any browser, nor to the address from which Azure serves its machines.
- A site whose name takes long to be found does not hold up other searches and pages.
- On Linux, if the system runs out of the memory that Miga is allowed, what is closed is the process that asked for too much, and not all of Miga.

## 0.5.0 (26 December 2026)
Lighter: a third less memory at rest, and less processor for each page. **To update,** run again the command you installed it with.

**Lighter**
- At rest, before the first search, it takes 94 MB instead of 138, with its SearXNG. After reading 12 pages and searching twice, 120 instead of 154, and
  42 instead of some 85 after a quarter of an hour without searches. Half of what Miga itself took was the official library
  of MCP, of which it used little. Now it speaks MCP with its own code, to the same agents and with the same two tools.
- Taking the text out of a page needs 31% less processor. In 249 real pages the text is the same, letter by letter.
- 14 packages fewer to download and to trust: 55 instead of 69, those of SearXNG included. It takes 10 MB less of disk.
- An agent that gives a wrong parameter is told in a few words what it has to be.

**Faster**
- It starts in 0.7 seconds instead of 1.1.
- No search waits for the disk. What it finds is written in the background: with a disk that other programs keep busy, the longest wait went from 1.2 seconds to 0.01.

**Corrected**
- When Brave hid where its results lead, the videos that it does show passed for a whole answer, and the other engines were not waited for: a question about bread got six videos and
  nothing else. It happened in 0.4.0.

## 0.4.0 (26 December 2026)
Faster when an agent sends several searches at once, and harder to stop. **To update,** run again the command you installed it with.

**Faster**
- Searches sent together share the search engines instead of waiting for one another. In 60 recorded searches sent two at a time, both are back in 0.9 seconds instead of 1.8, with no
  fewer answers and with 29% fewer requests to the engines. While Yahoo blocks your network it finds a little less: about 5 answers fewer of every 180.
- It starts in 1.1 seconds instead of 1.7.
- A program that asks again on the same connection no longer waits 40 ms for each answer.

**Lighter**
- After working it stays at 107 MB instead of 118. Just started, it takes the same as before.

**Corrected**
- Brave has begun to hide where its results lead, and Miga passed on addresses that nobody could open. Now they are left out, and another engine is asked. It happens in every version before
  this one.
- With many searches at once and an engine that hangs, some said that searching was unavailable although another engine worked: 2 of 9. Now, before giving up, it asks the engines that
  nobody has asked. It happened in 0.2.0 and 0.3.0.
- A page made on purpose of thousands of spaces could stop the service for 15 seconds or more. Now it takes nothing.

## 0.3.0 (24 December 2026)
It no longer needs Docker, on Windows, macOS or Linux. **To update,** run the command in the [README](https://github.com/MardsCE/Miga/blob/v0.3.0/README.md#or-with-one-command). It
stops the version that ran in Docker, keeps your settings, and deletes that version once this one works. If this one does not work on your computer, the other starts again.

**Lighter, and easier to install**
- One command on each system, Windows included, with no administrator and nothing to install first. It downloads about 120 MB instead of 176, and takes 230 MB of disk instead of 480.
- It uses less memory than in Docker, measured on Linux: 270 MB at its highest instead of 320, and 149 at rest instead of 201. After 15 minutes without searches SearXNG closes, and it stays at 87.
  [How it was measured](https://github.com/MardsCE/Miga/blob/v0.3.0/evals/README.md#memory-and-processor).
- `miga connect` and `miga disconnect` work the same on the three systems, with nine agents. They keep the comments of the files they edit.
- An update is first tried at another address, while the version you have is still at work. If it fails, nothing has been touched.
- With nobody asking, it hardly uses the processor: 0.08% of one core, or 0.16% in Docker, where it was 1%. The server sleeps until somebody asks, and SearXNG wakes up twice a second instead
  of ten times for each engine it has used.

**Finds more**
- It also looks for fragments of words when it chooses what to bring of a page, so it finds an answer written in another form or in a similar language. In 1,185 questions with
  a known answer, the text it sends had it in 870 instead of 743, with the same tokens. In 56 searches that agents had really made nothing changed. [How it was measured](https://github.com/MardsCE/Miga/blob/v0.3.0/docs/how-it-works.md#when-the-page-says-it-in-other-words).
- The first searches after a start no longer lose engines while the disk is busy.
- Pages that need JavaScript often say in their code what they are about: the description of a video, the text of a post. Now that arrives, with a warning that it is only that.
- It reads the PDF that a page shows inside, or says where it is, and brings lists of names that were left out before.
- It warns when a page brought very little text for the code it has, or when what matters in it is an image.

**Safer**
- What parses the pages gives up its permissions before it receives one, also in Docker. If a page took it over, it could not write files or start programs on any system, nor read your
  files or use the network on Linux and macOS. [What each system stops](https://github.com/MardsCE/Miga/blob/v0.3.0/docs/how-it-works.md#if-a-page-takes-over-what-reads-it), and what Windows does not.

**Corrected**
- If the system cleaned its temporary folder while Miga was open, it could stop reading pages until it was started again.
- The README said that nobody else is contacted, and in 0.2.0 and 0.1.0 it was not true: a plugin that SearXNG brings downloaded a list of rules, for cleaning addresses, from
  cdn.jsdelivr.net when it started, or from clearurls.xyz if the first one failed. Your searches were not in that request. That plugin is off now.

**Docker** is still there for those who want it: [how](https://github.com/MardsCE/Miga/blob/v0.3.0/docs/connect.md#with-docker).

## 0.2.0 (24 December 2026)
Faster, lighter on tokens, and with more ways to notice that something went wrong. **To update,** run again the command you installed it with.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/MardsCE/Miga/v0.2.0/docs/img/answers-dark.svg">
  <img alt="30 questions, a crumb for each. Reading pages, Miga brought 25 answers with no failed search, in 1.8 seconds and 1,586 tokens; wigolo 20, with 5 failed, in 3.9 seconds and 3,222 tokens. Without opening pages, Miga brought 24 with none failed, in 0.9 seconds and 784 tokens; wigolo 17, with 5 failed, in 0.9 seconds and 1,785 tokens." src="https://raw.githubusercontent.com/MardsCE/Miga/v0.2.0/docs/img/answers-light.svg">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/MardsCE/Miga/v0.2.0/docs/img/weight-dark.svg">
  <img alt="The same 12 pages and 4 searches. Memory while working, in MB: Miga 320, wigolo 1,624, TinySearch 1,365. Memory at rest five minutes later: 201, 788, 967. Processor seconds to read the 12 pages: 8, 341, 65." src="https://raw.githubusercontent.com/MardsCE/Miga/v0.2.0/docs/img/weight-light.svg">
</picture>

How it was measured, the rounds that went worse and the limits of the test: [evals](https://github.com/MardsCE/Miga/blob/v0.2.0/evals/README.md).

**Faster**
- The slowest page no longer decides how long a search takes: each page that arrives makes the wait for the rest shorter. In 160 recorded searches, against
  waiting for all of them up to 5 seconds, the median goes from 2.3 to 1.8 seconds, and 9 of 10 from under 4.2 to under 2.3, with the same 76 answers.
- Nor does the slowest search engine. Each one is asked on its own, and one that hangs does not hold up the others.
- Sites that turned Miga away are left alone for some hours instead of being tried in every search.

**Fewer tokens**
- A search brings what matters instead of always filling its limit: 2,312 → 1,691 tokens in the median of 482 recorded searches, with 247 of the 250 answers it brought before.
- Reading a page with a question returns up to 8,000 characters instead of 12,000, unless you ask for more.
- Shorter tool descriptions, which every conversation pays for: 471 → 395 tokens.

**Lighter**
- The processes that read pages close after a minute without work, and open again while the engines answer.
- A quarter less processor per page, and 40 MB less in each of those processes.

**More reliable**
- It notices the engines that block by answering something else, and rests them.
- It notices when only a part of a page arrived, recovers the rest when it can and warns when it cannot.
- It asks another engine when only one answered and found little, and recovers within seconds when your network comes back.
- Names such as `my_table` no longer arrive as `my\_table`.
- Pages dropped halfway no longer leave threads and open files behind.

**New**
- [`/passages`](https://github.com/MardsCE/Miga/blob/v0.2.0/docs/connect.md#anything-that-takes-a-searxng-address), an address for programs that take SearXNG but never open a page, such as LangChain:
  each result already says what the page has about the query.

## 0.1.0 (23 December 2026)
First version: search through SearXNG, page and PDF reading that says when it fails, MCP, and the SearXNG and Firecrawl formats.
