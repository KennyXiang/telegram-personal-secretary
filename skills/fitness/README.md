# skill: fitness（训练计划、训练记录、体重）

- **权限**：`store.own`、`notify.owner`
- **表**（migration 0005）：`fitness_plan`（weekday 1–7，没有行=休息日）、`workouts`（每天一条，再记覆盖）、`body_metrics`（每天一条：体重 kg、腰围 cm）
- **工具**：`get_plan(weekday?)` `set_plan(weekday, name, exercises)`（name 空=休息日）`log_workout(status, day?, note?)` `log_body(weight?, waist?, day?)` `fitness_history(days)`
- **命令**：`/workout`（今天的计划和记录）、`/weight 70.5`（记体重；不带数字看每周平均）
- **定时任务**：`fitness.morning` 默认每天 9:00，只在有计划的日子发当天动作 + 附言（设置 `fitness.reminder_note`），休息日不发。不调用 LLM。
- **原则**：不把提醒当成已训练；疼痛或疲劳优先调整，不催练；体重只看周平均。`context()` 每轮注入一行今日状态。
- **管理后台**：「健身」页可编辑每周计划、记训练和体重、看每周平均体重。

## D17 更新（覆盖上文旧默认行为）

合并开启时早报显示训练名和附言，/workout 查看动作，不追加催促。
