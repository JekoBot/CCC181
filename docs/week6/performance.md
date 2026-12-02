# Week 6 performance: indexes and EXPLAIN ANALYZE

## Test data

In my development database only, I ran `flask --app app seed-bulk`. It adds 200,000 tickets spread over the last 90 days (266,673 ticket item rows), almost all served, no-show or left, with the newest 300 still waiting. It then runs `ANALYZE` so the planner has up-to-date statistics. UniformQ has no users table, so there are no test users.

I measured three queries with [explain.sql](explain.sql):

```
Get-Content docs\week6\explain.sql | docker exec -i uniformq-db psql -U uniformq -d uniformq
```

1. **Position in line** (`queries.queue_position`): the window function over waiting tickets.
2. **Today by item** (`queries.today_by_item`): the report that finds today's tickets by `joined_at`.
3. **Does an item have tickets?**: the check before an item can be deleted in Manage items, by `item_id`.

## Before the new indexes

```
=== 1. Position in line (window function, queries.queue_position) ===
                                                                        QUERY PLAN                                                                        
----------------------------------------------------------------------------------------------------------------------------------------------------------
 Subquery Scan on line  (cost=42.45..46.34 rows=1 width=16) (actual time=0.268..0.269 rows=1 loops=1)
   Filter: (line.id = 200005)
   Rows Removed by Filter: 300
   Buffers: shared hit=12
   ->  WindowAgg  (cost=42.45..42.59 rows=300 width=28) (actual time=0.227..0.253 rows=301 loops=1)
         Buffers: shared hit=12
         ->  WindowAgg  (cost=0.35..38.84 rows=300 width=20) (actual time=0.051..0.174 rows=301 loops=1)
               Buffers: shared hit=12
               ->  Incremental Sort  (cost=0.22..33.59 rows=300 width=12) (actual time=0.046..0.120 rows=301 loops=1)
                     Sort Key: tickets.joined_at, tickets.id
                     Presorted Key: tickets.joined_at
                     Full-sort Groups: 10  Sort Method: quicksort  Average Memory: 26kB  Peak Memory: 26kB
                     Buffers: shared hit=12
                     ->  Index Scan using ix_tickets_waiting on tickets  (cost=0.15..20.09 rows=300 width=12) (actual time=0.008..0.048 rows=301 loops=1)
                           Buffers: shared hit=6
 Planning:
   Buffers: shared hit=9
 Planning Time: 0.141 ms
 Execution Time: 0.334 ms
(19 rows)

=== 2. Today by item (report, queries.today_by_item) ===
                                                                         QUERY PLAN                                                                          
-------------------------------------------------------------------------------------------------------------------------------------------------------------
 Sort  (cost=15423.58..15423.59 rows=3 width=53) (actual time=220.845..220.985 rows=3 loops=1)
   Sort Key: i.name
   Sort Method: quicksort  Memory: 25kB
   Buffers: shared hit=4012
   ->  HashAggregate  (cost=15423.50..15423.56 rows=3 width=53) (actual time=220.782..220.924 rows=3 loops=1)
         Group Key: i.id
         Batches: 1  Memory Usage: 24kB
         Buffers: shared hit=4009
         ->  Hash Left Join  (cost=6132.08..12756.77 rows=266673 width=33) (actual time=61.331..180.509 rows=266674 loops=1)
               Hash Cond: (ti.ticket_id = t.id)
               Buffers: shared hit=4009
               ->  Hash Right Join  (cost=1.07..5925.73 rows=266673 width=17) (actual time=0.023..77.041 rows=266674 loops=1)
                     Hash Cond: (ti.item_id = i.id)
                     Buffers: shared hit=1570
                     ->  Seq Scan on ticket_items ti  (cost=0.00..4235.73 rows=266673 width=8) (actual time=0.003..21.831 rows=266673 loops=1)
                           Buffers: shared hit=1569
                     ->  Hash  (cost=1.03..1.03 rows=3 width=13) (actual time=0.010..0.012 rows=3 loops=1)
                           Buckets: 1024  Batches: 1  Memory Usage: 9kB
                           Buffers: shared hit=1
                           ->  Seq Scan on items i  (cost=0.00..1.03 rows=3 width=13) (actual time=0.006..0.007 rows=3 loops=1)
                                 Buffers: shared hit=1
               ->  Hash  (cost=6126.02..6126.02 rows=399 width=20) (actual time=61.295..61.430 rows=426 loops=1)
                     Buckets: 1024  Batches: 1  Memory Usage: 29kB
                     Buffers: shared hit=2439
                     ->  Gather  (cost=1000.00..6126.02 rows=399 width=20) (actual time=60.949..61.358 rows=426 loops=1)
                           Workers Planned: 1
                           Workers Launched: 1
                           Buffers: shared hit=2439
                           ->  Parallel Seq Scan on tickets t  (cost=0.00..5086.12 rows=235 width=20) (actual time=58.683..58.786 rows=213 loops=2)
                                 Filter: (joined_at >= (date_trunc('day'::text, (now() AT TIME ZONE 'Asia/Manila'::text)) AT TIME ZONE 'Asia/Manila'::text))
                                 Rows Removed by Filter: 99790
                                 Buffers: shared hit=2439
 Planning:
   Buffers: shared hit=133
 Planning Time: 2.147 ms
 Execution Time: 221.041 ms
(36 rows)

=== 3. Does an item have tickets? (Manage items, before deleting an item) ===
                                                          QUERY PLAN                                                          
------------------------------------------------------------------------------------------------------------------------------
 Aggregate  (cost=4529.93..4529.94 rows=1 width=8) (actual time=9.136..12.594 rows=1 loops=1)
   Buffers: shared hit=1569
   ->  Gather  (cost=1000.00..4529.93 rows=1 width=0) (actual time=9.131..12.586 rows=0 loops=1)
         Workers Planned: 1
         Workers Launched: 1
         Buffers: shared hit=1569
         ->  Parallel Seq Scan on ticket_items  (cost=0.00..3529.83 rows=1 width=0) (actual time=7.367..7.368 rows=0 loops=2)
               Filter: (item_id = 3)
               Rows Removed by Filter: 133336
               Buffers: shared hit=1569
 Planning:
   Buffers: shared hit=6
 Planning Time: 0.139 ms
 Execution Time: 12.629 ms
(14 rows)
```

What I see:

1. **Position in line: 0.334 ms.** It already uses `ix_tickets_waiting`, the partial index from Week 4, so it reads only the 301 waiting rows instead of 200,000. But that index is only on `joined_at`, so PostgreSQL still adds an **Incremental Sort** step to put tickets with the same `joined_at` in `id` order.
2. **Today by item: 221.041 ms.** **Parallel Seq Scan on tickets**: it reads every ticket and throws away 99,790 rows per worker to find the 426 from today.
3. **Does an item have tickets: 12.629 ms.** **Parallel Seq Scan on ticket_items**: it reads all 266,673 rows to learn that none use PE Jacket.

## After the new indexes

PASTE AFTER OUTPUT HERE

## Comparison

TO WRITE AFTER MEASURING
