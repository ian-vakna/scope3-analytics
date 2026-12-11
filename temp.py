import pandas as pd

df = pd.read_parquet(r"C:\Users\ian_a\Projects\UMCG-scope3\pipeline\output\06_leveranciers.parquet")

df.head(2000).to_parquet("temp.parquet", engine='pyarrow')

print(df.info())