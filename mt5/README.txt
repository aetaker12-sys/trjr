TradeDesk Pro MT5 Auto Capture (v1.8.1)

This build fixes the main historical screenshot defects found in v1.7.

1) Copy mt5/Experts/TradeDeskPro_AutoCapture.mq5 into MT5 -> File -> Open Data Folder -> MQL5 -> Experts.
2) Copy mt5/Templates/TradeDeskPro_User.tpl into MQL5/Profiles/Templates.
3) Compile in MetaEditor and attach the EA to an M1 chart.
4) CaptureScale defaults to -1. This copies the actual CHART_SCALE from the chart hosting the EA. Set CaptureScale to 0..5 only if you intentionally want to override the host chart's zoom.
5) The temporary chart uses M1 for every symbol, applies the supplied personal template, and keeps screen-anchored Map Manager controls.
6) Old price/time drawings are filtered against the screenshot's actual visible time and candle-price range on ALL symbols, including the template's source symbol. This prevents old US30/XAU levels from distorting the historical screenshot.
7) Fixed vertical scale is enabled BEFORE CHART_FIXED_MIN / CHART_FIXED_MAX are assigned. The bounds are calculated from the actual visible M1 candles, not stale template objects or unrelated execution prices.
8) If an entry/exit timestamp is inside the screenshot but its execution price is far outside the visible M1 candle range, the EA rejects that image and logs the mismatch instead of saving a misleading/empty screenshot.
9) The EA verifies the target candle is in the viewport and applies a correction if the actual viewport differs from the intended center.
10) Short trades are captured in one frame. Trades that do not fit at the exact zoom are captured in separate entry and exit frames at the same zoom.

Screenshots are saved to MT5 Common Files/TradeDeskPro. In TradeDesk Pro use Settings -> Sync MT5 History & Screenshots.

Important:
- Keep the chart hosting the EA at the zoom level you want copied. The EA reads that zoom automatically.
- The output dimensions default to 1272x585, matching the reference screenshots supplied in this project.
- MT5 historical deals do not store the original chart zoom or the exact chart screen at execution time. Historical images are reconstructed from M1 market data.
- The custom indicator SessionWindowsPro_3_0.ex5 referenced by the template must be installed if you want its plots.
- Some manually drawn price/time objects from the live template are intentionally removed when they fall outside the historical screenshot's visible time/price window. Screen-anchored Map Manager controls are preserved.
- Compile and verify in the user's own MetaEditor/MT5. This environment cannot run MetaEditor or verify broker-specific MQL5 behavior.
