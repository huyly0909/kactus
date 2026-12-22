import { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { ArrowLeft } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { useFormatDateTime } from '@/hooks/useFormatDateTime';
import { useOHLCV, useStock } from '@/hooks/useMarketQuery';
import { fmt, fmtChange, fmtCompact, toneOf } from '@/lib/format';
import { cn } from '@/lib/utils';
import { PriceChart } from '@modules/market/components/PriceChart';
import type { OHLCVInterval } from '@/types/market';

/** The intervals the DNSE crawl stores — anything else would read as empty. */
const INTERVALS: OHLCVInterval[] = ['1D', '1W'];

interface StatProps {
  label: string;
  value: string;
  className?: string;
}

function Stat({ label, value, className }: StatProps) {
  return (
    <div>
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className={cn('text-lg font-semibold tabular-nums', className)}>{value}</p>
    </div>
  );
}

/** One symbol — latest quote and price history. */
export function StockDetailPage() {
  const { t } = useTranslation();
  const { symbol = '' } = useParams<{ symbol: string }>();
  const fmtDateTime = useFormatDateTime();
  const [interval, setInterval] = useState<OHLCVInterval>('1D');

  const { data: detail, isLoading, isError } = useStock(symbol);
  const { data: candles, isLoading: candlesLoading } = useOHLCV(symbol, { interval, limit: 180 });

  if (isLoading) {
    return (
      <div className="space-y-4 p-6 md:p-8">
        <Skeleton className="h-10 w-64" />
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }

  if (isError || !detail) {
    return (
      <div className="p-6 md:p-8">
        <p className="text-sm text-muted-foreground">{t('market.stock.not_found')}</p>
        <Button variant="outline" className="mt-4" asChild>
          <Link to="/market/stocks">
            <ArrowLeft className="mr-1 h-4 w-4" />
            {t('common.back')}
          </Link>
        </Button>
      </div>
    );
  }

  const quote = detail.quote;

  return (
    <div className="p-6 md:p-8">
      <Button variant="ghost" size="sm" className="mb-4 -ml-2" asChild>
        <Link to="/market/stocks">
          <ArrowLeft className="mr-1 h-4 w-4" />
          {t('market.stock.title')}
        </Link>
      </Button>

      <div className="mb-6 flex flex-wrap items-center gap-3">
        <h1 className="text-2xl font-bold tracking-tight">{detail.symbol}</h1>
        <span className="text-sm text-muted-foreground">{detail.organ_name ?? ''}</span>
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader className="flex-row items-center justify-between space-y-0">
            <CardTitle className="text-base">{t('market.stock.price_history')}</CardTitle>
            <Select value={interval} onValueChange={(v) => setInterval(v as OHLCVInterval)}>
              <SelectTrigger className="w-28">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {INTERVALS.map((iv) => (
                  <SelectItem key={iv} value={iv}>
                    {t(`market.interval.${iv}`)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </CardHeader>
          <CardContent>
            {candlesLoading && <Skeleton className="h-64 w-full" />}
            {!candlesLoading && (candles?.length ?? 0) === 0 && (
              <p className="py-20 text-center text-sm text-muted-foreground">
                {t('market.stock.no_history')}
              </p>
            )}
            {!candlesLoading && (candles?.length ?? 0) > 0 && (
              <PriceChart candles={candles ?? []} />
            )}
          </CardContent>
        </Card>

        <Card className="self-start">
          <CardHeader>
            <CardTitle className="text-base">{t('market.stock.quote')}</CardTitle>
          </CardHeader>
          <CardContent className="grid grid-cols-2 gap-4">
            <Stat label={t('market.stock.price')} value={fmt(quote?.match_price)} />
            <Stat
              label={t('market.stock.change')}
              value={fmtChange(quote?.change, quote?.change_pct)}
              className={toneOf(quote?.change)}
            />
            <Stat label={t('market.stock.ref')} value={fmt(quote?.ref_price)} />
            <Stat label={t('market.stock.volume')} value={fmtCompact(quote?.accumulated_volume)} />
            <Stat label={t('market.stock.ceiling')} value={fmt(quote?.ceiling)} />
            <Stat label={t('market.stock.floor')} value={fmt(quote?.floor)} />
            <div className="col-span-2 text-xs text-muted-foreground">
              {t('market.updated_at')}: {fmtDateTime(quote?.crawled_at)}
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
