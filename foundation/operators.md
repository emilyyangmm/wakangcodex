# 算子目录（自动生成，勿手改）

- 来源：`E:\我的项目\8挖矿项目\wqb-mining\tracking\codex_operators.json`
- 生成时间：2026-11-12T12:02:13
- 数量：**84**

> scope 只有 `REGULAR` 的算子在常规 Alpha 里可用；标 `COMBO` 的不能用于常规挖矿。

| 算子 | 签名 | scope | 说明（截断） |
|---|---|---|---|
| `abs` | `abs(x)` | REGULAR | Returns the absolute value of a number, removing any negativ |
| `add` | `add(x, y, filter = false), x + y` | REGULAR | Adds two or more inputs element wise. Set filter=true to tre |
| `and` | `and(input1, input2)` | REGULAR | Returns 1 ('true') if both inputs are 1 ('true'). Otherwise, |
| `bucket` | `bucket(rank(x), range=“0, 1, 0.1”, skipBoth=False, NaNGroup=False)
or
bucket(rank(x), buckets = “2,5,6,7,10”, skipBoth=False, NaNGroup=False)` | REGULAR | The bucket operator creates custom groups by dividing data i |
| `days_from_last_change` | `days_from_last_change(x)` | REGULAR | Calculates the number of days since the last change in the v |
| `densify` | `densify(x)` | REGULAR | Converts a grouping field of many buckets into lesser number |
| `divide` | `divide(x, y), x / y` | REGULAR | Returns x divided by y (x / y). Note: dividing by zero raise |
| `equal` | `input1 == input2` | REGULAR | Returns 1 ('true') if input1 and input2 are the same. Otherw |
| `greater` | `input1 > input2` | REGULAR | Returns 1 ('true') if input1 is a larger than input2. Otherw |
| `greater_equal` | `input1 >= input2` | REGULAR | Returns 1 ('true') if input1 is a larger or the same as inpu |
| `group_backfill` | `group_backfill(x, group, d, std = 4.0)` | REGULAR | Fills missing (NaN) values for instruments within the same g |
| `group_cartesian_product` | `group_cartesian_product(g1, g2)` | REGULAR | Merge two groups into one group. If originally there are len |
| `group_count` | `group_count(x, group)` | REGULAR | Gives the number of instruments in the same group (e.g. sect |
| `group_mean` | `group_mean(x, weight, group)` | REGULAR | Calculates the harmonic mean of a data field within each spe |
| `group_neutralize` | `group_neutralize(x, group)` | REGULAR | Neutralizes Alpha values within each specified group by subt |
| `group_rank` | `group_rank(x, group)` | REGULAR | Ranks each element within its group based on the input field |
| `group_scale` | `group_scale(x, group)` | REGULAR | Normalizes values within each group to a range between 0 and |
| `group_std_dev` | `group_std_dev(x, group)` | REGULAR | All elements in group equals to the standard deviation of th |
| `group_sum` | `group_sum(x, group)` | REGULAR | Sum of x for all instruments in the same group. |
| `group_zscore` | `group_zscore(x, group)` | REGULAR | Calculates the Z-score of each value within its group, showi |
| `hump` | `hump(x, hump = 0.01)` | REGULAR | Limits amount and magnitude of changes in input (thus reduci |
| `if_else` | `if_else(input1, input2, input 3)` | REGULAR | The if_else operator returns one of two values based on a co |
| `inverse` | `inverse(x)` | REGULAR | Returns the reciprocal of x (1 / x). Note: errors when x = 0 |
| `is_nan` | `is_nan(input)` | REGULAR | If (input == NaN) return 1 else return 0 |
| `kth_element` | `kth_element(x, d, k, ignore=“NaN”)` | REGULAR | Returns the K-th value from a time series by looking back ov |
| `last_diff_value` | `last_diff_value(x, d)` | REGULAR | Returns the most recent value of x from the past d days that |
| `less` | `input1 < input2` | REGULAR | Returns 1 ('true') if input1 is a smaller than input2. Other |
| `less_equal` | `input1 <= input2` | REGULAR | Returns 1 ('true') if input1 is a smaller or the same as inp |
| `log` | `log(x)` | REGULAR | Calculates the natural logarithm of the input value. Commonl |
| `max` | `max(x, y, ..)` | REGULAR | Maximum value of all inputs. At least 2 inputs are required |
| `min` | `min(x, y ..)` | REGULAR | Minimum value of all inputs. At least 2 inputs are required |
| `multiply` | `multiply(x ,y, ... , filter=false), x * y` | REGULAR | Multiplies two or more inputs element wise. Set filter=true  |
| `normalize` | `normalize(x, useStd = false, limit = 0.0)` | REGULAR | Centers a daily cross section by subtracting the market mean |
| `not` | `not(x)` | REGULAR | Returns the logical negation of x. Returns 0 when x is 1 (‘t |
| `not_equal` | `input1!= input2` | REGULAR | Returns 1 ('true') if input1 and input2 are different number |
| `or` | `or(input1, input2)` | REGULAR | Returns 1 if either input is true (either input1 or input2 h |
| `pasteurize` | `pasteurize(x)` | REGULAR | Set to NaN if x is INF or if the underlying instrument is no |
| `power` | `power(x, y)` | REGULAR | Returns x raised to the power of y (x ^ y). Note: power(x, y |
| `quantile` | `quantile(x, driver = gaussian, sigma = 1.0)` | REGULAR | Ranks and shifts a vector of Alpha values, then applies a ch |
| `rank` | `rank(x, rate=2)` | REGULAR | Ranks the values of the input x among all instruments, retur |
| `reverse` | `reverse(x)` | REGULAR | - x |
| `scale` | `scale(x, scale=1, longscale=1, shortscale=1)` | REGULAR | Scales the input so that the sum of absolute values across a |
| `sign` | `sign(x)` | REGULAR | Returns the sign of a number: +1 for positive, -1 for negati |
| `signed_power` | `signed_power(x, y)` | REGULAR | x raised to the power of y such that final result preserves  |
| `sqrt` | `sqrt(x)` | REGULAR | Returns the non-negative square root of x. Equivalent to pow |
| `subtract` | `subtract(x, y, filter=false), x - y` | REGULAR | Subtracts inputs left to right: x ? y ? … Supports two or mo |
| `tail` | `tail(x, lower = 0, upper = 0, newval = 0)` | REGULAR | If (x > lower AND x < upper) return newval, else return x. L |
| `trade_when` | `trade_when(x, y, z)` | REGULAR | The trade_when operator changes Alpha values only when a spe |
| `ts_arg_max` | `ts_arg_max(x, d)` | REGULAR | Returns the number of days since the maximum value occurred  |
| `ts_arg_min` | `ts_arg_min(x, d)` | REGULAR | Returns the number of days since the minimum value occurred  |
| `ts_av_diff` | `ts_av_diff(x, d)` | REGULAR | Calculates the difference between a value and its mean over  |
| `ts_backfill` | `ts_backfill(x,lookback = d, k=1)` | REGULAR | Replaces missing (NaN) values in a time series with the most |
| `ts_corr` | `ts_corr(x, y, d)` | REGULAR | Calculates the Pearson correlation between two variables, x  |
| `ts_count_nans` | `ts_count_nans(x ,d)` | REGULAR | Counts the number of missing (NaN) values in a data series o |
| `ts_covariance` | `ts_covariance(y, x, d)` | REGULAR | Calculates the covariance between two time-series variables, |
| `ts_decay_linear` | `ts_decay_linear(x, d, dense = false)` | REGULAR | Applies a linear decay to time-series data over a set number |
| `ts_delay` | `ts_delay(x, d)` | REGULAR | Returns the value of a variable x from d days ago. Use this  |
| `ts_delta` | `ts_delta(x, d)` | REGULAR | Calculates the difference between a value and its delayed ve |
| `ts_ir` | `ts_ir(x, d)` | REGULAR | Return information ratio ts_mean(x, d) / ts_std_dev(x, d) |
| `ts_kurtosis` | `ts_kurtosis(x, d)` | REGULAR | Returns kurtosis of x for the last d days |
| `ts_max_diff` | `ts_max_diff(x, d)` | REGULAR | Returns x - ts_max(x, d) |
| `ts_mean` | `ts_mean(x, d)` | REGULAR | Calculates the simple average (mean) value of a variable x o |
| `ts_product` | `ts_product(x, d)` | REGULAR | Returns the product of the values of x over the past d days. |
| `ts_quantile` | `ts_quantile(x,d, driver="gaussian" )` | REGULAR | Calculates the ts_rank of the input and transforms it using  |
| `ts_rank` | `ts_rank(x, d, constant = 0)` | REGULAR | Ranks the value of a variable for each instrument over a spe |
| `ts_regression` | `ts_regression(y, x, d, lag = 0, rettype = 0)` | REGULAR | Returns various parameters related to regression function |
| `ts_returns` | `ts_returns (x, d, mode = 1)` | REGULAR | Returns the relative change in the x value |
| `ts_scale` | `ts_scale(x, d, constant = 0)` | REGULAR | Scales a time series to a 0–1 range based on its minimum and |
| `ts_std_dev` | `ts_std_dev(x, d)` | REGULAR | Calculates the standard deviation of a data series x over th |
| `ts_step` | `ts_step(1)` | REGULAR | Returns a counter of days, incrementing by one each day. |
| `ts_sum` | `ts_sum(x, d)` | REGULAR | Sum values of x for the past d days. |
| `ts_target_tvr_decay` | `ts_target_tvr_decay(x, lambda_min=0, lambda_max=1, target_tvr=0.1)` | REGULAR | Tune "ts_decay" to have a turnover equal to a certain target |
| `ts_target_tvr_hump` | `ts_target_tvr_hump(x, lambda_min=0, lambda_max=1, target_tvr=0.1)` | REGULAR | Tune "hump" to have a turnover equal to a certain target wit |
| `ts_zscore` | `ts_zscore(x, d)` | REGULAR | Calculates the Z-score of a time series, showing how far tod |
| `vec_avg` | `vec_avg(x)` | REGULAR | Calculates the mean (average) of all elements in a vector fi |
| `vec_count` | `vec_count(x)` | REGULAR | Number of elements in vector field x |
| `vec_max` | `vec_max(x)` | REGULAR | Maximum value form vector field x |
| `vec_min` | `vec_min(x)` | REGULAR | Minimum value form vector field x |
| `vec_range` | `vec_range(x)` | REGULAR | Difference between maximum and minimum element in vector fie |
| `vec_stddev` | `vec_stddev(x)` | REGULAR | Standard Deviation of vector field x |
| `vec_sum` | `vec_sum(x)` | REGULAR | Calculates the sum of all values in a vector field. |
| `vector_neut` | `vector_neut(x, y)` | REGULAR | For given vectors x and y, it finds a new vector x* (output) |
| `winsorize` | `winsorize(x, std=4)` | REGULAR | Winsorize limits values in a data to within a specified numb |
| `zscore` | `zscore(x)` | REGULAR | Z-score is a numerical measurement that describes a value's  |
