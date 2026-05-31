THIS IS A LOW LATENCY PROJECT

BETFAIR EXCHANGE STREAM API (we are using the delayed data stream) - https://betfair-developer-docs.atlassian.net/wiki/spaces/1smk3cen4v3lu3yomq5qye0ni/pages/2687786/Getting+Started

MATCHBOOK API (used via polling) - https://developers.matchbook.com/docs/getting-started

https://developers.matchbook.com/reference/login

# Project Plan

The initial focus is to build a working end-to-end betting exchange pipeline across Betfair, Matchbook, and BetDAQ.

The first stage is market data ingestion, pulling exchange information from each source in a consistent and reliable way. After ingestion, the data will be normalised into a shared internal format so that prices, liquidity, events, runners, and market states can be compared across exchanges.

Once the base data layer is working, strategy logic will sit on top of the normalised data to identify potential opportunities. This will then feed into the execution layer, which will handle order placement, tracking, and risk controls.

After the core pipeline is functional, the focus will shift towards latency optimisation across ingestion, processing, strategy evaluation, and execution.

All components should be developed with rigorous testing, logging, and benchmarking to ensure correctness, reliability, and measurable performance improvements.
