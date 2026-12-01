TradeDesk Pro MT5 Auto Capture (v3.21)

WebSync installation (hosted website)
1) Use Experts/TradeDeskPro_WebSync.ex5, or compile TradeDeskPro_WebSync.mq5.
2) Attach it to one chart and enable Algo Trading.
3) In the website open Settings -> WebSync and copy Server URL and API Key.
4) Paste both values into the Expert inputs. Never share the API Key with another user.
5) In MT5 open Tools -> Options -> Expert Advisors, enable WebRequest and add only the website origin, for example:
   https://aminmrp.pythonanywhere.com
6) The Expert sends closed positions and their M5/H1 screenshots directly over HTTPS. Repeated scans are idempotent and do not create duplicate trades.

Screenshot framing (v3.21)
- TradeRightSpacePercent defaults to 50 and keeps a trade closed on the newest candle in the horizontal center.
- MT5 accepts values from 10 to 50. Lower values move a newly closed trade closer to the right edge.
- The Expert rebuilds v3.21 screenshots once in the background; the server still de-duplicates trades by account and position ID.

The hosted WebSync version does not need access to the server filesystem. MT5 must be open only while it is expected to discover and upload newly closed positions. When reopened later, it scans history and uploads positions it has not sent before.
The Expert also sends the MT5 login, server, broker, currency, leverage, balance and equity. TradeDesk creates or updates the matching connected account automatically and organizes its trades and screenshots under that account.

Installation
1) In MT5 choose File -> Open Data Folder.
2) Copy Experts/TradeDeskPro_AutoCapture.mq5 to MQL5/Experts.
3) Copy Templates/TradeDeskPro_User.tpl to MQL5/Profiles/Templates.
4) Open the MQ5 file in MetaEditor, compile it, and attach the Expert to any chart.
5) Enable Algo Trading. The Expert scans closed positions every 30 seconds.

Screenshot behavior
- Each closed position is reconstructed from the history of its actual broker symbol.
- Every position receives verified M1, M5 and H1 views around the actual entry and exit.
- Screenshot framing measures the rendered candle count and re-locks the trade midpoint after the selected template finishes loading.
- Entry and exit are marked with vertical lines, price lines, arrows, symbol, side, timeframe, and timestamps.
- The price scale is calculated from the visible candles of the target symbol and includes both execution prices. No symbol-specific price or digit assumptions are used.
- Screen-anchored template panels and controls are preserved while stale price/time objects are removed.
- Images are named position_<position-id>_<timeframe>_v321_context.png. The site validates the position id before attaching them.
- Account balance before/after, account growth inputs, cash risk, risk percentage, used margin, planned R:R, holding time, MFE, and MAE are exported automatically for the performance summary.

Useful inputs
- M1BarsBeforeEntry / M1BarsAfterExit: wide intraday context around the trade.
- M5BarsBeforeEntry / M5BarsAfterExit: execution-view context.
- H1BarsBeforeEntry / H1BarsAfterExit: structure-view context.
- M1/M5/H1VisibleCandles: symbol-independent framing targets (220/110/60). The Expert measures the real rendered viewport and selects the closest scale that still contains the complete trade.
- CaptureM1 / CaptureM5 / CaptureH1: choose the three context frames sent for every closed position.
- ForceRegenerateScreenshots: one-shot rebuild on attach. It automatically stops forcing after the first synchronization pass.
- MaximumPositions / HistoryDays: limit history processing time.

Output
The manifest and screenshots are published to:
Terminal/Common/Files/TradeDeskPro

Use Settings -> Sync MT5 History & Screenshots in TradeDesk Pro to import them.

Notes
- MT5 history does not contain an original screen image or the original chart timeframe/zoom. Historical screenshots are reconstructed from broker candle data.
- The supplied template references SessionWindowsPro_3_0.ex5. Install that custom indicator if its plots are required.
- This source was compiled with MetaEditor 5 with 0 errors and 0 warnings. Broker-specific symbols still require their historical candles to be available in Market Watch.
- WebRequest cannot run in the MT5 Strategy Tester. Test WebSync on a demo account in the terminal.
