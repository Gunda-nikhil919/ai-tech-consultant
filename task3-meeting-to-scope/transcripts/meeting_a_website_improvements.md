# Meeting A — Website Improvements (discovery call)

Date: 2026-11-18
Client: Maya Chen, owner of CityLoop (local activities directory)
Attendees: Maya Chen (client), Alex (consultant)

Alex: Thanks for joining, Maya. Today I'd like to understand what is not working with cityloop.com and what you'd like to improve.
Maya: Sure. The big one is search. When people search our site they can't find things properly. It's our number one complaint.
Alex: Can you describe what happens today when someone searches?
Maya: They type something like "yoga downtown" and get results from three years ago, or businesses that closed. Relevance is bad.
Alex: So freshness and ranking both matter. Do you know how many listings you have?
Maya: About 2,400 active listings. Roughly 600 are probably stale.
Alex: Okay. When you say "make search better", what would good look like?
Maya: Customers find the right business on the first page. That's it. No pogo-sticking.
Alex: Got it. You mentioned filters in your email. Which filters do you need?
Maya: Yes, filters. Category obviously. And neighborhood — we have twelve neighborhoods. Price range would be nice, like free, under fifty, premium.
Alex: Should price filter use a field you already collect?
Maya: We collect a price range on the listing form, but half the members leave it blank.
Alex: That's a gap we'd need to handle — maybe "unknown" bucket. Any others?
Maya: Open now would be great. People search at 8pm wanting somewhere open.
Alex: Open-now needs opening hours data. Do listings have it?
Maya: Some do. The big chains all do. The small yoga studios, not always.
Alex: So we'd show the filter only when data exists? Or a partial-results warning?
Maya: Partial warning, I think. Don't hide results silently.
Alex: Agreed. Let's talk mobile. What's wrong there?
Maya: On phones the map view is unusable. Pins overlap and tapping zooms instead of opening the listing.
Alex: Is the map a core part of your traffic?
Maya: About a third of searches use the map. People look for things near them.
Alex: We could change tap behavior so the first tap opens the listing card, with a separate zoom control.
Maya: Yes please. And the cards are tiny. Bigger images on mobile.
Alex: Design-wise, is that within your brand refresh or separate?
Maya: Separate for now. Brand refresh is next quarter, don't couple them.
Alex: Understood — we'll keep visual changes minimal for this phase.
Maya: Good.
Alex: Let's talk deadlines. Is there a date driving this?
Maya: Our big partner announcement is March 1st. We want this live by mid-February.
Alex: Mid-February it is. Any budget range you've set aside?
Maya: We were thinking around fifteen thousand for this phase.
Alex: I'll be honest, filters plus map plus search ranking might not all fit in one phase. We can prioritize.
Maya: Prioritize search relevance and filters first. Map second.
Alex: Who on your side provides content and validates results?
Maya: Me, mostly. My developer Omar handles DNS and deploys.
Alex: Perfect. Can Omar give us staging access?
Maya: I'll ask him this week.
Alex: Do you have analytics on search currently?
Maya: Google Analytics, basic. We log zero-result searches in a spreadsheet manually.
Alex: We should add a zero-result search dashboard. Useful for you after launch too.
Maya: Yes, that's actually valuable. Add it.
Alex: Anything else on your wish list?
Maya: The blog doesn't show on mobile at all. Just blank.
Alex: Is that a theme bug or content issue?
Maya: Theme, we think. Started after an update in September.
Alex: We'll investigate first — could be a config fix rather than code.
Maya: If it's a settings thing, even better.
Alex: Regarding search ranking, do you want editorial boosting? Like pin certain listings?
Maya: We already pin our sponsors manually. Keep that ability.
Alex: So sponsored pinning must survive the new search.
Maya: Yes. Sponsors pay for that position.
Alex: Understood, that's a hard requirement then.
Maya: Right.
Alex: Let's confirm scope for a first proposal: search relevance improvements, the three filters with partial-data handling, zero-result analytics, sponsor pinning preserved, mobile map tap fix, and blog fix investigation.
Maya: That sounds right. Mobile card sizes too, if it's cheap.
Alex: I'll estimate it as a small item and we can decide.
Maya: Sure.
Alex: Exclusions — anything you know you don't want?
Maya: No redesign. No app. No new membership features this round.
Alex: Noted. Last thing — how do you measure success after launch?
Maya: Fewer zero-result searches. More listings contacted per visitor. And my support inbox quieter.
Alex: Great, I'll put those in as acceptance measures. I'll send a scope of work and estimate by Friday.
Maya: Perfect. Thanks Alex.
Alex: Thanks, Maya. Talk Friday.
