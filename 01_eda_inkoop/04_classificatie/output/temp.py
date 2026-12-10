import pandas as pd

df = pd.read_parquet(r"C:\Users\ian_a\Projects\UMCG-scope3\01_eda_inkoop\04_classificatie\output\spend_2025_geclassificeerd.parquet", engine="pyarrow")

df.head(200).to_csv("temp.csv")