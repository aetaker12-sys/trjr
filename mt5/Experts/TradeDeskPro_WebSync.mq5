#property copyright "TradeDesk Pro"
#property version   "3.16"
#property strict

// TradeDesk Pro MT5 history exporter and context screenshot generator.
// Screenshots are reconstructed from broker history; they are not snapshots
// of the terminal at the original execution time.

input group "Screenshot context"
enum ENUM_TDP_TEMPLATE
  {
   TEMPLATE_NONE=0,              // No template
   TEMPLATE_CURRENT_CHART=1,     // Use the chart where the Expert is attached
   TEMPLATE_TRADEDESK_USER=2,    // TradeDeskPro_User.tpl
   TEMPLATE_USER_1=3,            // UserTemplate1.tpl
   TEMPLATE_USER_2=4,            // UserTemplate2.tpl
   TEMPLATE_USER_3=5,            // UserTemplate3.tpl
   TEMPLATE_USER_4=6,            // UserTemplate4.tpl
   TEMPLATE_USER_5=7             // UserTemplate5.tpl
  };
input ENUM_TDP_TEMPLATE TemplatePreset          = TEMPLATE_NONE;
input ENUM_TIMEFRAMES ExecutionTimeframe        = PERIOD_M5;
input ENUM_TIMEFRAMES HigherTimeframe           = PERIOD_H1;
input bool            CaptureM1                 = true;
input int             M1BarsBeforeEntry         = 42;
input int             M1BarsAfterExit           = 24;
input int             M5BarsBeforeEntry         = 18;
input int             M5BarsAfterExit           = 10;
input int             H1BarsBeforeEntry         = 6;
input int             H1BarsAfterExit           = 4;
input int             MaximumCandlesInFrame     = 160;
input int             M1CaptureScale            = 4;    // More context without tiny candles.
input int             M5CaptureScale            = 5;    // Closer execution view.
input int             H1CaptureScale            = 5;    // Closer structure view.
input int             ImageWidth                = 1272;
input int             ImageHeight               = 585;
input int             RenderDelayMilliseconds   = 700;
input int             SyncIntervalSeconds       = 30;
input int             HistoryDays               = 3650;
input int             MaximumPositions          = 250;
input int             MaximumScreenshotSetsPerCycle = 2; // Keep terminal responsive.
input bool            ForceRegenerateScreenshots= false;
input group "TradeDesk WebSync"
input bool            EnableWebSync              = true;
input string          ServerURL                   = "https://aminmrp.pythonanywhere.com";
input string          ApiKey                      = "";
input bool            UploadWebScreenshots        = true;
input bool            ForceWebResync              = false;
input int             WebTimeoutMilliseconds      = 15000;

const string OUTPUT_FOLDER = "TradeDeskPro";
const string MANIFEST_FILE = "TradeDeskPro\\history.csv";
const string CAPTURE_VERSION = "v316";

bool g_syncing=false;
datetime g_last_account_sync=0;
bool g_web_connected=false;
bool g_force_capture_pending=false;

struct TradeRecord
  {
   ulong             ticket;
   ulong             position_id;
   string            symbol;
   string            side;
   double            volume;
   datetime          open_time;
   datetime          close_time;
   double            entry_price;
   double            exit_price;
   double            sl;
   double            tp;
   double            profit;
   double            commission;
   double            swap;
   double            balance_before;
   double            balance_after;
   double            risk_amount;
   double            risk_percent;
   double            margin_used;
   double            rr_planned;
   double            mfe;
   double            mae;
  };

struct BalanceSnapshot
  {
   ulong             position_id;
   double            before;
   double            after;
  };

int OnInit()
  {
   g_force_capture_pending=ForceRegenerateScreenshots;
   FolderCreate(OUTPUT_FOLDER);
   FolderCreate(OUTPUT_FOLDER,FILE_COMMON);
   if(TemplatePreset==TEMPLATE_CURRENT_CHART && !ChartSaveTemplate(0,"TradeDeskPro_Current.tpl"))
      Print("TradeDesk Pro: could not save the current chart template. error=",GetLastError());
   EventSetTimer((int)MathMax(5,SyncIntervalSeconds));
   if(EnableWebSync && EffectiveApiKey()=="")
      Print("TradeDesk WebSync: ApiKey is empty. Copy it from Website > Settings > WebSync.");
   if(EnableWebSync)
      Print("TradeDesk WebSync: add ",ServerURL," to Tools > Options > Expert Advisors > Allow WebRequest.");
   // Network and screenshot work starts from OnTimer so attaching the Expert
   // never blocks the user's chart or immediately opens capture charts.
   Print("TradeDesk WebSync: background synchronization is scheduled.");
   return(INIT_SUCCEEDED);
  }

void OnDeinit(const int reason)
  {
   EventKillTimer();
  }

void OnTimer()
  {
   if(EnableWebSync && EffectiveApiKey()!="" && (g_last_account_sync==0 || TimeCurrent()-g_last_account_sync>=300))
      SyncAccountToWeb();
   SyncHistory();
  }

bool IsTradeDeal(const ulong deal)
  {
   ENUM_DEAL_TYPE type=(ENUM_DEAL_TYPE)HistoryDealGetInteger(deal,DEAL_TYPE);
   return(type==DEAL_TYPE_BUY || type==DEAL_TYPE_SELL);
  }

bool PositionIsOpen(const ulong position_id)
  {
   for(int i=0;i<PositionsTotal();i++)
     {
      ulong ticket=PositionGetTicket(i);
      if(ticket==0)
         continue;
      if((ulong)PositionGetInteger(POSITION_IDENTIFIER)==position_id)
         return(true);
     }
   return(false);
  }

bool ContainsPosition(const ulong &items[],const ulong value)
  {
   for(int i=0;i<ArraySize(items);i++)
      if(items[i]==value)
         return(true);
   return(false);
  }

bool BuildTradeRecord(const ulong position_id,TradeRecord &record)
  {
   record.ticket=0;
   record.position_id=position_id;
   record.symbol="";
   record.side="";
   record.volume=0.0;
   record.open_time=0;
   record.close_time=0;
   record.entry_price=0.0;
   record.exit_price=0.0;
   record.sl=0.0;
   record.tp=0.0;
   record.profit=0.0;
   record.commission=0.0;
   record.swap=0.0;
   record.balance_before=0.0;
   record.balance_after=0.0;
   record.risk_amount=0.0;
   record.risk_percent=0.0;
   record.margin_used=0.0;
   record.rr_planned=0.0;
   record.mfe=0.0;
   record.mae=0.0;

   if(!HistorySelectByPosition(position_id))
      return(false);

   double entry_value=0.0,entry_volume=0.0;
   double exit_value=0.0,exit_volume=0.0;
   int total=HistoryDealsTotal();
   for(int i=0;i<total;i++)
     {
      ulong deal=HistoryDealGetTicket(i);
      if(deal==0 || !IsTradeDeal(deal))
         continue;

      string symbol=HistoryDealGetString(deal,DEAL_SYMBOL);
      if(record.symbol=="" && symbol!="")
         record.symbol=symbol;

      ENUM_DEAL_ENTRY entry=(ENUM_DEAL_ENTRY)HistoryDealGetInteger(deal,DEAL_ENTRY);
      ENUM_DEAL_TYPE type=(ENUM_DEAL_TYPE)HistoryDealGetInteger(deal,DEAL_TYPE);
      datetime deal_time=(datetime)HistoryDealGetInteger(deal,DEAL_TIME);
      double price=HistoryDealGetDouble(deal,DEAL_PRICE);
      double volume=HistoryDealGetDouble(deal,DEAL_VOLUME);

      record.profit+=HistoryDealGetDouble(deal,DEAL_PROFIT);
      record.commission+=HistoryDealGetDouble(deal,DEAL_COMMISSION)+
                         HistoryDealGetDouble(deal,DEAL_FEE);
      record.swap+=HistoryDealGetDouble(deal,DEAL_SWAP);

      double deal_sl=HistoryDealGetDouble(deal,DEAL_SL);
      double deal_tp=HistoryDealGetDouble(deal,DEAL_TP);
      // Keep the earliest non-zero protection levels as the planned risk,
      // rather than a stop/target modified later during trade management.
      if(record.sl<=0.0 && deal_sl>0.0) record.sl=deal_sl;
      if(record.tp<=0.0 && deal_tp>0.0) record.tp=deal_tp;

      if(entry==DEAL_ENTRY_IN || entry==DEAL_ENTRY_INOUT)
        {
         if(record.open_time==0 || deal_time<record.open_time)
           {
            record.open_time=deal_time;
            record.side=(type==DEAL_TYPE_BUY ? "BUY" : "SELL");
           }
         entry_value+=price*volume;
         entry_volume+=volume;
        }

      if(entry==DEAL_ENTRY_OUT || entry==DEAL_ENTRY_OUT_BY || entry==DEAL_ENTRY_INOUT)
        {
         if(deal_time>=record.close_time)
           {
            record.close_time=deal_time;
            record.ticket=deal;
           }
         exit_value+=price*volume;
         exit_volume+=volume;
        }
     }

   if(record.symbol=="" || record.open_time==0 || record.close_time==0 || entry_volume<=0.0)
      return(false);

   record.volume=entry_volume;
   record.entry_price=entry_value/entry_volume;
   record.exit_price=(exit_volume>0.0 ? exit_value/exit_volume : 0.0);
   return(record.ticket>0);
  }

double DealBalanceEffect(const ulong deal)
  {
   return(HistoryDealGetDouble(deal,DEAL_PROFIT)+
          HistoryDealGetDouble(deal,DEAL_COMMISSION)+
          HistoryDealGetDouble(deal,DEAL_SWAP)+
          HistoryDealGetDouble(deal,DEAL_FEE));
  }

int FindBalanceSnapshot(const BalanceSnapshot &snapshots[],const ulong position_id)
  {
   for(int i=0;i<ArraySize(snapshots);i++)
      if(snapshots[i].position_id==position_id)
         return(i);
   return(-1);
  }

void BuildBalanceSnapshots(BalanceSnapshot &snapshots[])
  {
   ArrayResize(snapshots,0);
   int total=HistoryDealsTotal();
   double selected_change=0.0;
   for(int i=0;i<total;i++)
     {
      ulong deal=HistoryDealGetTicket(i);
      if(deal>0)
         selected_change+=DealBalanceEffect(deal);
     }

   // ACCOUNT_BALANCE excludes floating P/L. Reversing the selected ledger
   // gives the exact account balance immediately before the first selected deal.
   double running_balance=AccountInfoDouble(ACCOUNT_BALANCE)-selected_change;
   for(int i=0;i<total;i++)
     {
      ulong deal=HistoryDealGetTicket(i);
      if(deal==0)
         continue;
      ulong position_id=(ulong)HistoryDealGetInteger(deal,DEAL_POSITION_ID);
      int index=-1;
      if(position_id>0)
        {
         index=FindBalanceSnapshot(snapshots,position_id);
         if(index<0)
           {
            index=ArraySize(snapshots);
            ArrayResize(snapshots,index+1);
            snapshots[index].position_id=position_id;
            snapshots[index].before=running_balance;
            snapshots[index].after=running_balance;
           }
        }

      running_balance+=DealBalanceEffect(deal);
      if(index>=0)
         snapshots[index].after=running_balance;
     }
  }

void CalculateTradeMetrics(TradeRecord &record,const BalanceSnapshot &snapshots[])
  {
   int snapshot=FindBalanceSnapshot(snapshots,record.position_id);
   if(snapshot>=0)
     {
      record.balance_before=snapshots[snapshot].before;
      record.balance_after=snapshots[snapshot].after;
     }

   ENUM_ORDER_TYPE order_type=(record.side=="BUY" ? ORDER_TYPE_BUY : ORDER_TYPE_SELL);
   double calculated=0.0;
   if(record.sl>0.0 && OrderCalcProfit(order_type,record.symbol,record.volume,
                                      record.entry_price,record.sl,calculated))
      record.risk_amount=MathAbs(calculated);
   if(record.balance_before>0.0 && record.risk_amount>0.0)
      record.risk_percent=record.risk_amount/record.balance_before*100.0;
   if(OrderCalcMargin(order_type,record.symbol,record.volume,record.entry_price,calculated))
      record.margin_used=MathAbs(calculated);
   if(record.tp>0.0 && record.risk_amount>0.0 &&
      OrderCalcProfit(order_type,record.symbol,record.volume,
                      record.entry_price,record.tp,calculated))
      record.rr_planned=MathAbs(calculated)/record.risk_amount;

   // M1 is used only for excursion metrics; the screenshot can use an adaptive
   // timeframe. Positive magnitudes make MFE/MAE easy to compare with 1R.
   MqlRates rates[];
   int copied=CopyRates(record.symbol,PERIOD_M1,record.open_time,record.close_time,rates);
   if(copied<=0)
      return;
   double highest=rates[0].high,lowest=rates[0].low;
   for(int i=1;i<copied;i++)
     {
      highest=MathMax(highest,rates[i].high);
      lowest=MathMin(lowest,rates[i].low);
     }
   double favorable_price=(record.side=="BUY" ? highest : lowest);
   double adverse_price=(record.side=="BUY" ? lowest : highest);
   if(OrderCalcProfit(order_type,record.symbol,record.volume,
                      record.entry_price,favorable_price,calculated))
      record.mfe=MathMax(0.0,calculated);
   if(OrderCalcProfit(order_type,record.symbol,record.volume,
                      record.entry_price,adverse_price,calculated))
      record.mae=MathMax(0.0,-calculated);
  }

string FormatTime(const datetime value)
  {
   MqlDateTime parts;
   TimeToStruct(value,parts);
   return(StringFormat("%04d-%02d-%02d %02d:%02d:%02d",
                       parts.year,parts.mon,parts.day,parts.hour,parts.min,parts.sec));
  }

string TimeframeName(const ENUM_TIMEFRAMES timeframe)
  {
   string name=EnumToString(timeframe);
   StringReplace(name,"PERIOD_","");
   return(name);
  }

ENUM_TIMEFRAMES ChooseTimeframe(const datetime open_time,const datetime close_time)
  {
   return(ExecutionTimeframe);
  }

string SelectedTemplateName()
  {
   if(TemplatePreset==TEMPLATE_CURRENT_CHART) return("TradeDeskPro_Current.tpl");
   if(TemplatePreset==TEMPLATE_TRADEDESK_USER) return("TradeDeskPro_User.tpl");
   if(TemplatePreset==TEMPLATE_USER_1) return("UserTemplate1.tpl");
   if(TemplatePreset==TEMPLATE_USER_2) return("UserTemplate2.tpl");
   if(TemplatePreset==TEMPLATE_USER_3) return("UserTemplate3.tpl");
   if(TemplatePreset==TEMPLATE_USER_4) return("UserTemplate4.tpl");
   if(TemplatePreset==TEMPLATE_USER_5) return("UserTemplate5.tpl");
   return("");
  }

bool EnsureSeries(const string symbol,const ENUM_TIMEFRAMES timeframe,
                  const datetime from_time,const datetime to_time)
  {
   if(!SymbolSelect(symbol,true))
     {
      Print("TradeDesk Pro: cannot select symbol ",symbol," error=",GetLastError());
      return(false);
     }

   MqlRates rates[];
   for(int attempt=0;attempt<30;attempt++)
     {
      ResetLastError();
      int copied=CopyRates(symbol,timeframe,from_time,to_time,rates);
      if(copied>=3)
         return(true);
      Sleep(200);
     }
   Print("TradeDesk Pro: price history unavailable for ",symbol," ",TimeframeName(timeframe),
         " error=",GetLastError());
   return(false);
  }

void RemoveForeignChartObjects(const long chart_id)
  {
   int total=ObjectsTotal(chart_id,-1,-1);
   for(int i=total-1;i>=0;i--)
     {
      string name=ObjectName(chart_id,i,-1,-1);
      if(name=="")
         continue;
      // Templates may contain trading panels, horizontal levels and labels.
      // Keep indicator buffers/styles, but never let their UI objects leak into
      // a journal screenshot. TradeDesk objects are added with the TDP_ prefix.
      if(StringFind(name,"TDP_")!=0)
         ObjectDelete(chart_id,name);
     }
  }

bool HasInteractiveTemplatePanel(const long chart_id)
  {
   int labels=0;
   int total=ObjectsTotal(chart_id,-1,-1);
   for(int i=0;i<total;i++)
     {
      string name=ObjectName(chart_id,i,-1,-1);
      if(name=="") continue;
      ENUM_OBJECT type=(ENUM_OBJECT)ObjectGetInteger(chart_id,name,OBJPROP_TYPE);
      if(type==OBJ_BUTTON || type==OBJ_EDIT || type==OBJ_RECTANGLE_LABEL ||
         type==OBJ_BITMAP_LABEL)
         return(true);
      if(type==OBJ_LABEL && ++labels>=4)
         return(true);
     }
   return(false);
  }

int CaptureScaleFor(const ENUM_TIMEFRAMES timeframe)
  {
   if(timeframe==PERIOD_M1) return((int)MathMax(0,MathMin(5,M1CaptureScale)));
   if(timeframe==PERIOD_H1) return((int)MathMax(0,MathMin(5,H1CaptureScale)));
   return((int)MathMax(0,MathMin(5,M5CaptureScale)));
  }

void StyleObject(const long chart_id,const string name,const color clr,const int width=1)
  {
   ObjectSetInteger(chart_id,name,OBJPROP_COLOR,clr);
   ObjectSetInteger(chart_id,name,OBJPROP_WIDTH,width);
   ObjectSetInteger(chart_id,name,OBJPROP_SELECTABLE,false);
   ObjectSetInteger(chart_id,name,OBJPROP_SELECTED,false);
   ObjectSetInteger(chart_id,name,OBJPROP_HIDDEN,true);
  }

void AddTradeMarkers(const long chart_id,const TradeRecord &record,
                     const datetime visible_from,const datetime visible_to,
                     const ENUM_TIMEFRAMES timeframe)
  {
   string prefix="TDP_"+(string)record.position_id+"_";
   color entry_color=(record.side=="BUY" ? clrLimeGreen : clrTomato);
   color exit_color=clrDeepSkyBlue;

   string name=prefix+"entry_time";
   ObjectCreate(chart_id,name,OBJ_VLINE,0,record.open_time,0);
   StyleObject(chart_id,name,entry_color,2);
   ObjectSetInteger(chart_id,name,OBJPROP_STYLE,STYLE_DASH);

   name=prefix+"exit_time";
   ObjectCreate(chart_id,name,OBJ_VLINE,0,record.close_time,0);
   StyleObject(chart_id,name,exit_color,2);
   ObjectSetInteger(chart_id,name,OBJPROP_STYLE,STYLE_DASH);

   name=prefix+"entry_price";
   ObjectCreate(chart_id,name,OBJ_TREND,0,visible_from,record.entry_price,
                visible_to,record.entry_price);
   StyleObject(chart_id,name,entry_color,2);
   ObjectSetInteger(chart_id,name,OBJPROP_RAY_LEFT,false);
   ObjectSetInteger(chart_id,name,OBJPROP_RAY_RIGHT,false);

   if(record.exit_price>0.0)
     {
      name=prefix+"exit_price";
      ObjectCreate(chart_id,name,OBJ_TREND,0,visible_from,record.exit_price,
                   visible_to,record.exit_price);
      StyleObject(chart_id,name,exit_color,2);
      ObjectSetInteger(chart_id,name,OBJPROP_RAY_LEFT,false);
      ObjectSetInteger(chart_id,name,OBJPROP_RAY_RIGHT,false);
     }

   name=prefix+"entry_arrow";
   ENUM_OBJECT arrow_type=(record.side=="BUY" ? OBJ_ARROW_BUY : OBJ_ARROW_SELL);
   ObjectCreate(chart_id,name,arrow_type,0,record.open_time,record.entry_price);
   StyleObject(chart_id,name,entry_color,3);

   if(record.exit_price>0.0)
     {
      name=prefix+"exit_arrow";
      ENUM_OBJECT exit_arrow=(record.side=="BUY" ? OBJ_ARROW_SELL : OBJ_ARROW_BUY);
      ObjectCreate(chart_id,name,exit_arrow,0,record.close_time,record.exit_price);
      StyleObject(chart_id,name,exit_color,3);
     }

   name=prefix+"summary";
   ObjectCreate(chart_id,name,OBJ_LABEL,0,0,0);
   ObjectSetInteger(chart_id,name,OBJPROP_CORNER,CORNER_LEFT_UPPER);
   ObjectSetInteger(chart_id,name,OBJPROP_XDISTANCE,12);
   ObjectSetInteger(chart_id,name,OBJPROP_YDISTANCE,18);
   ObjectSetInteger(chart_id,name,OBJPROP_COLOR,clrWhite);
   ObjectSetInteger(chart_id,name,OBJPROP_FONTSIZE,10);
   ObjectSetString(chart_id,name,OBJPROP_FONT,"Arial");
   ObjectSetString(chart_id,name,OBJPROP_TEXT,
                   record.symbol+"  "+record.side+"  "+TimeframeName(timeframe)+
                   "  |  ENTRY "+FormatTime(record.open_time)+
                   "  |  EXIT "+FormatTime(record.close_time));
   ObjectSetInteger(chart_id,name,OBJPROP_SELECTABLE,false);
   ObjectSetInteger(chart_id,name,OBJPROP_HIDDEN,true);
  }

bool CalculateVisiblePriceRange(const string symbol,const ENUM_TIMEFRAMES timeframe,
                                const datetime from_time,const datetime to_time,
                                const TradeRecord &record,double &minimum,double &maximum)
  {
   MqlRates rates[];
   int copied=CopyRates(symbol,timeframe,from_time,to_time,rates);
   if(copied<=0)
      return(false);

   minimum=DBL_MAX;
   maximum=-DBL_MAX;
   for(int i=0;i<copied;i++)
     {
      if(rates[i].low<minimum) minimum=rates[i].low;
      if(rates[i].high>maximum) maximum=rates[i].high;
     }

   // Execution levels are always included. This makes the capture work for
   // symbols with very different prices/digits without hard-coded ranges.
   if(record.entry_price>0.0)
     {
      minimum=MathMin(minimum,record.entry_price);
      maximum=MathMax(maximum,record.entry_price);
     }
   if(record.exit_price>0.0)
     {
      minimum=MathMin(minimum,record.exit_price);
      maximum=MathMax(maximum,record.exit_price);
     }

   double point=SymbolInfoDouble(symbol,SYMBOL_POINT);
   if(point<=0.0) point=0.00001;
   double span=maximum-minimum;
   if(span<point*20.0) span=point*20.0;
   double padding=span*0.12;
   minimum-=padding;
   maximum+=padding;
   return(minimum<maximum);
  }

bool CaptureTradeAt(const TradeRecord &record,const ENUM_TIMEFRAMES timeframe,
                    const int bars_before,const int bars_after,string &screenshot)
  {
   screenshot="";
   string timeframe_name=TimeframeName(timeframe);
   int seconds=PeriodSeconds(timeframe);
   if(seconds<=0)
      return(false);

   datetime requested_from=record.open_time-(datetime)(MathMax(0,bars_before)*seconds);
   datetime requested_to=record.close_time+(datetime)(MathMax(0,bars_after)*seconds);
   if(!EnsureSeries(record.symbol,timeframe,requested_from,requested_to))
      return(false);

   int open_shift=iBarShift(record.symbol,timeframe,record.open_time,false);
   int exit_shift=iBarShift(record.symbol,timeframe,record.close_time,false);
   if(open_shift<0 || exit_shift<0)
     {
      Print("TradeDesk Pro: cannot locate entry/exit bars for position ",record.position_id);
      return(false);
     }

   string filename=StringFormat("position_%I64u_%s_%s_context.png",
                                record.position_id,timeframe_name,CAPTURE_VERSION);
   string common_path=OUTPUT_FOLDER+"\\"+filename;
   if(!g_force_capture_pending && FileIsExist(common_path,FILE_COMMON))
     {
      screenshot=filename;
      return(true);
     }

   long chart_id=ChartOpen(record.symbol,timeframe);
   if(chart_id==0)
     {
      Print("TradeDesk Pro: ChartOpen failed for ",record.symbol," error=",GetLastError());
      return(false);
     }

   bool result=false;
   ChartSetInteger(chart_id,CHART_BRING_TO_TOP,false);
   string template_name=SelectedTemplateName();
   if(template_name!="")
      ChartApplyTemplate(chart_id,template_name);
   Sleep(RenderDelayMilliseconds);
   // Templates saved from a working trading chart may contain a trade-manager
   // EA or panel. Such a template is unsafe for an unattended screenshot:
   // close that chart (which also unloads the panel) and continue cleanly.
   if(template_name!="" && HasInteractiveTemplatePanel(chart_id))
     {
      Print("TradeDesk Pro: template ",template_name,
            " contains an interactive panel; using a clean capture chart.");
      ChartClose(chart_id);
      chart_id=ChartOpen(record.symbol,timeframe);
      if(chart_id==0)
        {
         Print("TradeDesk Pro: clean ChartOpen failed for ",record.symbol,
               " error=",GetLastError());
         return(false);
        }
      ChartSetInteger(chart_id,CHART_BRING_TO_TOP,false);
      Sleep(RenderDelayMilliseconds);
     }
   ChartSetSymbolPeriod(chart_id,record.symbol,timeframe);
   ChartSetInteger(chart_id,CHART_AUTOSCROLL,false);
   ChartSetInteger(chart_id,CHART_SHIFT,false);
   ChartSetInteger(chart_id,CHART_MODE,CHART_CANDLES);
   ChartSetInteger(chart_id,CHART_SCALEFIX,false);
   ChartSetInteger(chart_id,CHART_SCALEFIX_11,false);
   ChartSetInteger(chart_id,CHART_SCALE_PT_PER_BAR,false);
   ChartSetInteger(chart_id,CHART_SHOW_TRADE_LEVELS,false);
   RemoveForeignChartObjects(chart_id);
   ChartRedraw(chart_id);
   Sleep(RenderDelayMilliseconds);

   int bars_total=Bars(record.symbol,timeframe);
   int available_after=(int)MathMin(MathMax(0,bars_after),exit_shift);
   int left_shift=(int)MathMin(bars_total-1,open_shift+MathMax(0,bars_before));
   int right_shift=(int)MathMax(0,exit_shift-available_after);
   int required_bars=(int)MathMax(1,left_shift-right_shift+1);
   int center_shift=(left_shift+right_shift)/2;

   int scale=CaptureScaleFor(timeframe);
   for(int candidate=scale;candidate>=0;candidate--)
     {
      ChartSetInteger(chart_id,CHART_SCALE,candidate);
      ChartRedraw(chart_id);
      Sleep(100);
      int visible=(int)ChartGetInteger(chart_id,CHART_VISIBLE_BARS);
      scale=candidate;
      if(visible>=required_bars)
         break;
     }

   int first_visible=-1,visible_bars=0,newest_shift=0;
   datetime visible_from=0,visible_to=0;
   bool viewport_ready=false;
   for(int navigation_attempt=0;navigation_attempt<4;navigation_attempt++)
     {
      ChartNavigate(chart_id,CHART_END,-center_shift);
      ChartRedraw(chart_id);
      Sleep(RenderDelayMilliseconds+(navigation_attempt*250));
      first_visible=(int)ChartGetInteger(chart_id,CHART_FIRST_VISIBLE_BAR);
      visible_bars=(int)ChartGetInteger(chart_id,CHART_VISIBLE_BARS);
      if(first_visible<0 || visible_bars<=0)
         continue;
      newest_shift=(int)MathMax(0,first_visible-visible_bars+1);
      visible_from=iTime(record.symbol,timeframe,first_visible);
      visible_to=iTime(record.symbol,timeframe,newest_shift)+seconds;
      if(visible_from>0 && visible_to>visible_from &&
         record.open_time>=visible_from && record.open_time<=visible_to &&
         record.close_time>=visible_from && record.close_time<=visible_to)
        {
         viewport_ready=true;
         break;
        }
     }
   if(!viewport_ready)
     {
      Print("TradeDesk Pro: entry/exit is outside viewport for position ",record.position_id,
            " first=",first_visible," newest=",newest_shift,
            " open=",open_shift," exit=",exit_shift,
            " visible_from=",FormatTime(visible_from)," visible_to=",FormatTime(visible_to));
      ChartClose(chart_id);
      return(false);
     }

   double minimum=0.0,maximum=0.0;
   if(!CalculateVisiblePriceRange(record.symbol,timeframe,visible_from,visible_to,
                                  record,minimum,maximum))
     {
      ChartClose(chart_id);
      return(false);
     }

   // Fixed scale must be enabled before assigning the symbol-specific range.
   ChartSetInteger(chart_id,CHART_SCALEFIX,true);
   ChartSetDouble(chart_id,CHART_FIXED_MIN,minimum);
   ChartSetDouble(chart_id,CHART_FIXED_MAX,maximum);
   AddTradeMarkers(chart_id,record,visible_from,visible_to,timeframe);
   ChartRedraw(chart_id);
   Sleep(RenderDelayMilliseconds);
   // A template indicator/EA can recreate its panel after the first cleanup.
   // Strip it one final time immediately before capture, preserving TDP markers.
   RemoveForeignChartObjects(chart_id);
   ChartRedraw(chart_id);

   string local_path=OUTPUT_FOLDER+"\\"+filename;
   FileDelete(local_path,0);
   ResetLastError();
   // ALIGN_RIGHT silently jumps a historical chart back to its newest bars in
   // several MT5 builds. ALIGN_LEFT preserves the viewport verified above.
   if(ChartScreenShot(chart_id,local_path,ImageWidth,ImageHeight,ALIGN_LEFT))
     {
      Sleep(500);
      if(FileCopy(local_path,0,common_path,FILE_COMMON|FILE_REWRITE))
        {
         screenshot=filename;
         result=true;
        }
      else
         Print("TradeDesk Pro: cannot copy screenshot to Common Files, error=",GetLastError());
      FileDelete(local_path,0);
     }
   else
      Print("TradeDesk Pro: ChartScreenShot failed for position ",record.position_id,
            " error=",GetLastError());

   ChartClose(chart_id);
   return(result);
  }

bool CaptureTrade(const TradeRecord &record,string &screenshots,string &timeframe_name)
  {
   string m1="",primary="",higher="";
   bool m1_ok=(CaptureM1 && ExecutionTimeframe!=PERIOD_M1 && HigherTimeframe!=PERIOD_M1 && CaptureTradeAt(record,PERIOD_M1,M1BarsBeforeEntry,M1BarsAfterExit,m1));
   bool primary_ok=CaptureTradeAt(record,ExecutionTimeframe,M5BarsBeforeEntry,M5BarsAfterExit,primary);
   bool higher_ok=(HigherTimeframe==ExecutionTimeframe ? primary_ok : CaptureTradeAt(record,HigherTimeframe,H1BarsBeforeEntry,H1BarsAfterExit,higher));
   screenshots="";
   if(m1_ok) screenshots=m1;
   if(primary_ok) screenshots+=(screenshots=="" ? "" : ";")+primary;
   if(HigherTimeframe!=ExecutionTimeframe && higher_ok) screenshots+=(screenshots=="" ? "" : ";")+higher;
   timeframe_name=TimeframeName(ExecutionTimeframe);
   return(m1_ok || primary_ok || higher_ok);
  }

bool ExpectedScreenshotsExist(const TradeRecord &record)
  {
   string name=StringFormat("position_%I64u_%s_%s_context.png",record.position_id,TimeframeName(ExecutionTimeframe),CAPTURE_VERSION);
   if(!FileIsExist(OUTPUT_FOLDER+"\\"+name,FILE_COMMON)) return(false);
   if(HigherTimeframe!=ExecutionTimeframe)
     {
      name=StringFormat("position_%I64u_%s_%s_context.png",record.position_id,TimeframeName(HigherTimeframe),CAPTURE_VERSION);
      if(!FileIsExist(OUTPUT_FOLDER+"\\"+name,FILE_COMMON)) return(false);
     }
   if(CaptureM1 && ExecutionTimeframe!=PERIOD_M1 && HigherTimeframe!=PERIOD_M1)
     {
      name=StringFormat("position_%I64u_M1_%s_context.png",record.position_id,CAPTURE_VERSION);
      if(!FileIsExist(OUTPUT_FOLDER+"\\"+name,FILE_COMMON)) return(false);
     }
   return(true);
  }

string JsonEscape(string value)
  {
   StringReplace(value,"\\","\\\\");
   StringReplace(value,"\"","\\\"");
   StringReplace(value,"\r","\\r");
   StringReplace(value,"\n","\\n");
   return(value);
  }

string WebBaseURL()
  {
   string url=ServerURL;
   while(StringLen(url)>0 && StringSubstr(url,StringLen(url)-1,1)=="/")
      url=StringSubstr(url,0,StringLen(url)-1);
   return(url);
  }

string EffectiveApiKey()
  {
   string value=ApiKey;
   StringTrimLeft(value);
   StringTrimRight(value);
   int marker=StringFind(value,"ApiKey=");
   if(marker>=0)
     {
      value=StringSubstr(value,marker+7);
      int newline=StringFind(value,"\n");
      if(newline>=0) value=StringSubstr(value,0,newline);
      StringReplace(value,"\r","");
      StringTrimLeft(value);
      StringTrimRight(value);
     }
   return(value);
  }

bool PostJSON(const string endpoint,const string payload,string &response)
  {
   string api_key=EffectiveApiKey();
   if(!EnableWebSync || api_key=="" || ServerURL=="")
      return(false);
   char body[],result[];
   StringToCharArray(payload,body,0,WHOLE_ARRAY,CP_UTF8);
   if(ArraySize(body)>0)
      ArrayResize(body,ArraySize(body)-1);
   string response_headers;
   string headers="Content-Type: application/json\r\nAccept: application/json\r\nX-API-Key: "+api_key+"\r\n";
   ResetLastError();
   int status=WebRequest("POST",WebBaseURL()+endpoint,headers,WebTimeoutMilliseconds,body,result,response_headers);
   response=CharArrayToString(result,0,WHOLE_ARRAY,CP_UTF8);
   if(status>=200 && status<300)
      return(true);
   if(status==401)
      Print("TradeDesk WebSync: API key rejected (HTTP 401). Copy ONLY the personal API Key from Website > Settings > WebSync and attach the Expert again.");
   else if(status==-1)
      Print("TradeDesk WebSync: request did not leave MT5. Check Allow WebRequest for ",WebBaseURL(),". MT5 error=",GetLastError());
   else
      Print("TradeDesk WebSync: POST ",endpoint," failed. HTTP=",status,
            " MT5 error=",GetLastError()," response=",response);
   return(false);
  }

string AccountMetadataJSON()
  {
   return("\"account_login\":\""+IntegerToString((long)AccountInfoInteger(ACCOUNT_LOGIN))+
          "\",\"account_server\":\""+JsonEscape(AccountInfoString(ACCOUNT_SERVER))+
          "\",\"account_company\":\""+JsonEscape(AccountInfoString(ACCOUNT_COMPANY))+
          "\",\"account_name\":\""+JsonEscape(AccountInfoString(ACCOUNT_NAME))+
          "\",\"account_currency\":\""+JsonEscape(AccountInfoString(ACCOUNT_CURRENCY))+
          "\",\"account_type\":\""+IntegerToString((long)AccountInfoInteger(ACCOUNT_TRADE_MODE))+
          "\",\"account_leverage\":"+IntegerToString((long)AccountInfoInteger(ACCOUNT_LEVERAGE))+
          ",\"account_balance\":"+DoubleToString(AccountInfoDouble(ACCOUNT_BALANCE),2)+
          ",\"account_equity\":"+DoubleToString(AccountInfoDouble(ACCOUNT_EQUITY),2));
  }

bool SyncAccountToWeb()
  {
   string response;
   bool ok=PostJSON("/api/mt5/connect","{"+AccountMetadataJSON()+"}",response);
   if(ok)
     {
      g_last_account_sync=TimeCurrent();
      if(!g_web_connected) Print("TradeDesk WebSync: connected successfully to ",WebBaseURL(),".");
      g_web_connected=true;
     }
   else g_web_connected=false;
   return(ok);
  }

string TradeJSON(const TradeRecord &record,const string timeframe_name)
  {
   int duration=(int)MathMax(0,((long)record.close_time-(long)record.open_time)/60);
   return("{\"ticket\":\""+IntegerToString((long)record.ticket)+
          "\",\"position_id\":\""+IntegerToString((long)record.position_id)+
          "\",\"symbol\":\""+JsonEscape(record.symbol)+
          "\",\"timeframe\":\""+JsonEscape(timeframe_name)+
          "\",\"side\":\""+JsonEscape(record.side)+
          "\",\"volume\":"+DoubleToString(record.volume,4)+
          ",\"open_time\":\""+JsonEscape(FormatTime(record.open_time))+
          "\",\"close_time\":\""+JsonEscape(FormatTime(record.close_time))+
          "\",\"entry\":"+DoubleToString(record.entry_price,8)+
          ",\"exit\":"+DoubleToString(record.exit_price,8)+
          ",\"sl\":"+DoubleToString(record.sl,8)+
          ",\"tp\":"+DoubleToString(record.tp,8)+
          ",\"profit\":"+DoubleToString(record.profit,2)+
          ",\"commission\":"+DoubleToString(record.commission,2)+
          ",\"swap\":"+DoubleToString(record.swap,2)+
          ",\"balance_before\":"+DoubleToString(record.balance_before,2)+
          ",\"balance_after\":"+DoubleToString(record.balance_after,2)+
          ",\"risk_amount\":"+DoubleToString(record.risk_amount,2)+
          ",\"risk_percent\":"+DoubleToString(record.risk_percent,4)+
          ",\"margin_used\":"+DoubleToString(record.margin_used,2)+
          ",\"rr_planned\":"+DoubleToString(record.rr_planned,4)+
          ",\"duration_minutes\":"+IntegerToString(duration)+
          ",\"mfe\":"+DoubleToString(record.mfe,2)+
          ",\"mae\":"+DoubleToString(record.mae,2)+
          ","+AccountMetadataJSON()+
          ",\"trade_status\":\"Closed\"}");
  }

bool UploadScreenshot(const ulong position_id,const string filename)
  {
   string path=OUTPUT_FOLDER+"\\"+filename;
   int file=FileOpen(path,FILE_READ|FILE_BIN|FILE_COMMON|FILE_SHARE_READ);
   if(file==INVALID_HANDLE)
     {
      Print("TradeDesk WebSync: screenshot not found: ",path," error=",GetLastError());
      return(false);
     }
   int size=(int)FileSize(file);
   if(size<=0 || size>8000000)
     {
      FileClose(file);
      Print("TradeDesk WebSync: invalid screenshot size: ",size);
      return(false);
     }
   uchar raw[],key[],encoded[];
   ArrayResize(raw,size);
   uint read=FileReadArray(file,raw,0,size);
   FileClose(file);
   if(read!=(uint)size || CryptEncode(CRYPT_BASE64,raw,key,encoded)<=0)
     {
      Print("TradeDesk WebSync: cannot encode screenshot ",filename," error=",GetLastError());
      return(false);
     }
   string base64_data=CharArrayToString(encoded,0,WHOLE_ARRAY,CP_UTF8);
   string upper_filename=filename;
   StringToUpper(upper_filename);
   string frame=TimeframeName(ExecutionTimeframe);
   string prefix=StringFormat("POSITION_%I64u_",position_id);
   int frame_start=StringFind(upper_filename,prefix);
   if(frame_start>=0)
     {
      frame_start+=StringLen(prefix);
      int frame_end=StringFind(upper_filename,"_",frame_start);
      if(frame_end>frame_start)
         frame=StringSubstr(upper_filename,frame_start,frame_end-frame_start);
     }
   string payload="{\"position_id\":\""+IntegerToString((long)position_id)+
                  "\",\"timeframe\":\""+frame+"\","+AccountMetadataJSON()+",\"image_base64\":\""+base64_data+"\"}";
   string response;
   return(PostJSON("/api/mt5/screenshot",payload,response));
  }

bool SyncTradeToWeb(const TradeRecord &record,const string screenshots,const string timeframe_name)
  {
   if(!EnableWebSync || EffectiveApiKey()=="")
      return(false);
   // Version the local marker so a repaired/new server connection gets one safe
   // history replay. The server de-duplicates by account and position ID.
   string marker="TDPWS316_"+IntegerToString((long)AccountInfoInteger(ACCOUNT_LOGIN))+"_"+IntegerToString((long)record.position_id);
   if(!ForceWebResync && GlobalVariableCheck(marker))
      return(true);
   string response;
   if(!PostJSON("/api/mt5/deal",TradeJSON(record,timeframe_name),response))
      return(false);
   bool complete=true;
   if(UploadWebScreenshots && screenshots!="")
     {
      string files[];
      int count=StringSplit(screenshots,';',files);
      for(int i=0;i<count;i++)
         if(files[i]!="" && !UploadScreenshot(record.position_id,files[i])) complete=false;
     }
   if(complete && !ForceWebResync)
      GlobalVariableSet(marker,(double)TimeCurrent());
   return(complete);
  }

void SyncHistory()
  {
   if(g_syncing)
      return;
   g_syncing=true;

   datetime to_time=TimeCurrent();
   datetime from_time=to_time-(datetime)((long)MathMax(1,HistoryDays)*86400);
   if(!HistorySelect(from_time,to_time))
     {
      Print("TradeDesk Pro: HistorySelect failed, error=",GetLastError());
      g_syncing=false;
      return;
     }

   ulong positions[];
   int deals=HistoryDealsTotal();
   for(int i=0;i<deals;i++)
     {
      ulong deal=HistoryDealGetTicket(i);
      if(deal==0 || !IsTradeDeal(deal))
         continue;
      ENUM_DEAL_ENTRY entry=(ENUM_DEAL_ENTRY)HistoryDealGetInteger(deal,DEAL_ENTRY);
      if(entry!=DEAL_ENTRY_OUT && entry!=DEAL_ENTRY_OUT_BY && entry!=DEAL_ENTRY_INOUT)
         continue;
      ulong position_id=(ulong)HistoryDealGetInteger(deal,DEAL_POSITION_ID);
      if(position_id==0 || PositionIsOpen(position_id) || ContainsPosition(positions,position_id))
         continue;
      int size=ArraySize(positions);
      ArrayResize(positions,size+1);
      positions[size]=position_id;
     }

   BalanceSnapshot balance_snapshots[];
   BuildBalanceSnapshots(balance_snapshots);

   string temp_manifest=OUTPUT_FOLDER+"\\history.tmp.csv";
   int file=FileOpen(temp_manifest,FILE_WRITE|FILE_CSV|FILE_ANSI|FILE_COMMON|FILE_SHARE_READ,',');
   if(file==INVALID_HANDLE)
     {
      Print("TradeDesk Pro: cannot open manifest, error=",GetLastError());
      g_syncing=false;
      return;
     }

   FileWrite(file,"ticket","position_id","symbol","timeframe","side","volume",
              "open_time","close_time","entry","exit","sl","tp","profit",
              "commission","swap","balance_before","balance_after","risk_amount",
              "risk_percent","margin_used","rr_planned","duration_minutes","mfe","mae",
              "setup","session","source","trade_status","screenshot");

   int first=(int)MathMax(0,ArraySize(positions)-MathMax(1,MaximumPositions));
   int exported=0,captured=0,processed_sets=0;
   for(int i=first;i<ArraySize(positions);i++)
     {
      TradeRecord record;
      if(!BuildTradeRecord(positions[i],record))
         continue;
      CalculateTradeMetrics(record,balance_snapshots);

      string screenshot="",timeframe_name=TimeframeName(ExecutionTimeframe);
      string marker="TDPWS316_"+IntegerToString((long)AccountInfoInteger(ACCOUNT_LOGIN))+"_"+IntegerToString((long)record.position_id);
      bool needs_work=(!EnableWebSync || ForceWebResync || !GlobalVariableCheck(marker) || !ExpectedScreenshotsExist(record));
      if(needs_work)
        {
         int cycle_limit=(int)MathMax(1,MaximumScreenshotSetsPerCycle);
         if(processed_sets<cycle_limit)
           {
            if(GlobalVariableCheck(marker) && !ExpectedScreenshotsExist(record)) GlobalVariableDel(marker);
            if(CaptureTrade(record,screenshot,timeframe_name)) captured++;
            SyncTradeToWeb(record,screenshot,timeframe_name);
            processed_sets++;
           }
        }

      FileWrite(file,record.ticket,record.position_id,record.symbol,timeframe_name,
                 record.side,record.volume,FormatTime(record.open_time),
                 FormatTime(record.close_time),record.entry_price,record.exit_price,
                 record.sl,record.tp,record.profit,record.commission,record.swap,
                 record.balance_before,record.balance_after,record.risk_amount,
                 record.risk_percent,record.margin_used,record.rr_planned,
                 (int)MathMax(0,((long)record.close_time-(long)record.open_time)/60),
                 record.mfe,record.mae,
                 "","","MT5","Closed",screenshot);
      exported++;
     }
   FileFlush(file);
   FileClose(file);

   if(!FileCopy(temp_manifest,FILE_COMMON,MANIFEST_FILE,FILE_COMMON|FILE_REWRITE))
      Print("TradeDesk Pro: cannot publish history.csv, error=",GetLastError());
   FileDelete(temp_manifest,FILE_COMMON);

   Print("TradeDesk Pro: exported ",exported," positions; screenshots ready ",captured,
         "; folder=Terminal\\Common\\Files\\TradeDeskPro");
   // Force is deliberately one-shot. Missing files are still retried normally,
   // but existing screenshots are never regenerated every timer cycle.
   g_force_capture_pending=false;
   g_syncing=false;
  }
