# Planner benchmarks

```
run time: 2026-12-12 03:24:00 Hora estándar romance
platform: local

[
  {
    "profile": "2.31",
    "goal": "overlap",
    "size": 72,
    "max_depth": 7,
    "target": 139637976735744,
    "max_nodes": 60000,
    "max_chunks": 4,
    "repeat": 3,
    "times_s": [
      0.037733299999672454,
      0.02072790000056557,
      0.02039899999908812
    ],
    "time_min_s": 0.02039899999908812,
    "time_max_s": 0.037733299999672454,
    "time_mean_s": 0.026286733333108714,
    "plan_found": true,
    "steps_in_plan": 6,
    "nodes_explored": 543
  },
  {
    "profile": "2.31",
    "goal": "leak",
    "size": 1280,
    "max_depth": 3,
    "target": 139637976735744,
    "max_nodes": 60000,
    "max_chunks": 4,
    "repeat": 3,
    "times_s": [
      0.0003032000004168367,
      0.0001978999989660224,
      0.0002223999999841908
    ],
    "time_min_s": 0.0001978999989660224,
    "time_max_s": 0.0003032000004168367,
    "time_mean_s": 0.0002411666664556833,
    "plan_found": true,
    "steps_in_plan": 2,
    "nodes_explored": 3
  },
  {
    "profile": "2.35",
    "goal": "poison",
    "size": 72,
    "max_depth": 8,
    "target": 139637976735744,
    "max_nodes": 60000,
    "max_chunks": 4,
    "repeat": 3,
    "times_s": [
      0.005486699999892153,
      0.005285799999910523,
      0.0051950999986729585
    ],
    "time_min_s": 0.0051950999986729585,
    "time_max_s": 0.005486699999892153,
    "time_mean_s": 0.005322533332825212,
    "plan_found": true,
    "steps_in_plan": 5,
    "nodes_explored": 155
  }
]
```

## 2.31 overlap size=0x48

- goal: overlap
- size: 0x48
- max_depth: 7
- plan found: True
- steps: 6
- nodes explored: 543
- time min: 0.020399s
- time max: 0.037733s
- time mean: 0.026287s

## 2.31 leak size=0x500

- goal: leak
- size: 0x500
- max_depth: 3
- plan found: True
- steps: 2
- nodes explored: 3
- time min: 0.000198s
- time max: 0.000303s
- time mean: 0.000241s

## 2.35 poison size=0x48

- goal: poison
- size: 0x48
- max_depth: 8
- plan found: True
- steps: 5
- nodes explored: 155
- time min: 0.005195s
- time max: 0.005487s
- time mean: 0.005323s

