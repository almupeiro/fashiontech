# Glossary

What the words on the page and in this repository mean. No technical background needed for the first three sections. The Spanish term is in brackets.

## Reading the brand ranking

A line in **This week → What got covered → Brands** looks like this:

> **Jordan** ▬▬▬ 4 · 4 sources

It means: this week, **4 articles** mentioned Jordan, and they came from **4 different news sites**. Two brands with the same number of articles can be very different:

| Brand | Articles | Sources | How to read it |
| --- | --- | --- | --- |
| Jordan | 4 | 4 | All the sites we read mentioned it: a shared topic |
| Dior | 4 | 2 | The same number of articles, from half the sites |
| adidas | 7 | 2 | More articles than Jordan, but from fewer sites: some of them write about it a lot |

*(Real figures for the week of 21 December 2026, as of 23 December.)*

The ranking measures **how much fashion news talks about a brand**. It does not measure sales, popularity or whether the news is good or bad.

## What we count

| Term | Meaning |
| --- | --- |
| **Source** (*medio*) | A news site we read. There are four: FashionUnited, WWD, Hypebeast and Highsnobiety. Also called a *news outlet*; the page avoids that word because in fashion an outlet is a discount shop |
| **Article** (*artículo*) | One piece published by one source. We store its title, date, link and short summary, never the full text |
| **Story** (*historia*) | The event an article is about. Two sources covering the same auction are two articles and one story. **The rankings count articles, not stories**: about 2% of articles repeat a story, so the difference is small |
| **Fashion article** (*artículo de moda*) | An article mainly about fashion. The sources also publish about cars, music or technology; those are left out of the rankings |
| **Mention** (*mención*) | A brand, colour, material or garment named in an article. However many times one article names it, it counts once |
| **Brand** (*marca*) | A fashion brand, designer label, retailer or fashion group (Kering, LVMH). Investors, museums, events and people are not brands, unless a designer's name is also their label |
| **Alias** (*alias*) | Another name of the same brand: Christian Dior is counted as Dior, and adidas Originals as adidas. The list is [`dbt/seeds/brand_aliases.csv`](../dbt/seeds/brand_aliases.csv) |

## Reading the page

| Term | Meaning |
| --- | --- |
| **Week** (*semana*) | Monday to Sunday, named after its Monday, by publication date (UTC) |
| **So far / in progress** (*en curso*) | The week is not over, so its numbers will still grow |
| **Top 15 of 171** | 171 brands were mentioned and the 15 at the top are shown. The ranking is a top 10; brands tied for the last place are added, up to 15 |
| **Kind of news** (*tipo de noticia*) | Each article has one: *launch* (new product or collection), *collaboration*, *sale* (discounts, resale, auctions), *runway* (fashion shows and fashion weeks), *business* (results, shops, executives) or *other* |
| **Weekly brief** (*boletín*) | A one-page summary of a finished week, written by AI, with links to the articles it cites |
| **Updated … ago** | When we last read the sources. It happens every six hours while the computer is on |
| **Daily cap** (*tope diario*) | The most the app may spend on AI in a day. When it is reached, it stops asking the AI until midnight |

## Technical terms

| Term | Meaning |
| --- | --- |
| **Feed (RSS)** | The list of latest articles that a site publishes for other programs to read |
| **LLM** (*modelo de lenguaje*) | The AI model that reads and writes text. Here it labels the articles, answers questions and writes the brief |
| **Tag** (*etiqueta*) | A label the LLM gives an article: its brands, colours, materials, garments and kind of news |
| **Agent** (*agente*) | The part behind **Ask**: an LLM that decides which data to look up, looks it up and answers from it |
| **Token** | A piece of a word, the unit AI providers charge by |
| **Run** (*ejecución*) | One use of the AI (a question, a brief, a round of tagging), recorded with its cost |
| **Schema version** (*versión del esquema*) | The number of the current set of tagging rules. When the rules change, the articles are tagged again |
| **Precision** (*precisión*) | Of the brands the AI tagged, how many are right |
| **Recall** (*cobertura*) | Of the brands that were really there, how many the AI found |
| **Gold labels / holdout** | Articles labelled by a person, to check the AI against. The *holdout* ones were not used to write the rules, so their score is fairer |
| **Mart** | A clean table, ready to be queried. The page and the agent read these |
| **Seed** | A small hand-kept list loaded as a table, such as the brand aliases |
