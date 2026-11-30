import pandas as pd

df = pd.read_csv("data/raw_no_show.csv")

print("Số dòng, số cột:", df.shape)
print("\nTên các cột:")
print(df.columns.tolist())
print("\n5 dòng đầu:")
print(df.head())
print("\nKiểu dữ liệu từng cột:")
print(df.dtypes)
print("\nCó giá trị thiếu (null) không:")
print(df.isnull().sum())
print("\nTỉ lệ No-show:")
print(df['No-show'].value_counts(normalize=True))