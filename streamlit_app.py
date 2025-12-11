import streamlit as st
import sqlite3
import pandas as pd
import requests
import datetime
from typing import Union, Dict, Any, List # 確保 List 導入，以防低版本 Python 錯誤

# --- Configuration & Database Setup ---
DB_NAME = "sqliteddata.db"
# CWA 數據集 F-A0010-001 (農用氣象預報)
BASE_CWA_URL = "https://opendata.cwa.gov.tw/fileapi/v1/opendataapi/F-A0010-001"

def init_db():
    """Create database and table if not exists"""
    try:
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS daily_temperature (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                location TEXT NOT NULL,
                date TEXT NOT NULL,
                max_temp INTEGER,
                min_temp INTEGER,
                source TEXT,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(location, date)
            );
        """)
        conn.commit()
        conn.close()
    except sqlite3.Error as e:
        st.error(f"Error initializing database: {e}")
        
# ----------------------------------------------------
# 爬蟲與儲存邏輯 (基於您的 crawler.py 修改，使其接受 API Key)
# ----------------------------------------------------
def crawl_and_save(api_key: str):
    """Crawl CWA API and save temperature data to SQLite"""
    
    # 組合完整的 API URL
    cwa_url = f"{BASE_CWA_URL}?Authorization={api_key}&downloadType=WEB&format=JSON"
    
    try:
        # WARNING: Disabling SSL verification is a security risk.
        # Only use this if you are sure about the network environment.
        response = requests.get(cwa_url, timeout=30, verify=False)
        response.raise_for_status()
        data = response.json()

        # 檢查是否有 API 錯誤訊息 (如果 CWA 格式允許)
        if 'cwaopendata' not in data:
            return f"API Format Error or Bad Key: {data.get('message', 'Check key and endpoint.')}"

        locations = (
            data["cwaopendata"]
                ["resources"]["resource"]
                ["data"]["agrWeatherForecasts"]
                ["weatherForecasts"]["location"]
        )
        
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        inserted_count = 0

        for loc in locations:
            location_name = loc["locationName"]
            max_list = loc["weatherElements"]["MaxT"]["daily"]
            min_list = loc["weatherElements"]["MinT"]["daily"]

            for max_t, min_t in zip(max_list, min_list):
                cursor.execute("""
                    INSERT OR REPLACE INTO daily_temperature
                    (location, date, max_temp, min_temp, source)
                    VALUES (?, ?, ?, ?, ?)
                """, (
                    location_name,
                    max_t["dataDate"],
                    int(max_t["temperature"]),
                    int(min_t["temperature"]),
                    "CWA F-A0010-001"
                ))
                inserted_count += 1

        conn.commit()
        conn.close()
        return f"✅ Successfully crawled and saved {inserted_count} records."

    except requests.exceptions.HTTPError as e:
        if e.response.status_code in [401, 403]:
            return "❌ API Error: Invalid Authorization Key."
        return f"❌ HTTP Error: {e}"
    except Exception as e:
        return f"❌ An unexpected error occurred during crawling: {e}"


# ----------------------------------------------------
# 資料庫讀取邏輯
# ----------------------------------------------------
def get_data_from_db(location: str):
    """Reads temperature forecast data for a specific location from SQLite."""
    try:
        conn = sqlite3.connect(DB_NAME)
        # 查詢特定地點的所有記錄，並按日期排序
        query = f"""
            SELECT date, max_temp, min_temp 
            FROM daily_temperature 
            WHERE location = ? 
            ORDER BY date ASC
        """
        df = pd.read_sql_query(query, conn, params=(location,))
        conn.close()
        
        # 轉換日期格式
        df['date'] = pd.to_datetime(df['date'])
        
        return df
        
    except sqlite3.Error as e:
        st.error(f"Database error when reading data: {e}")
        return pd.DataFrame()


# ----------------------------------------------------
# Streamlit 主介面
# ----------------------------------------------------
def main():
    st.set_page_config(page_title="Taiwan Weather Forecast", page_icon="🇹🇼", layout="wide")
    st.title("🇹🇼 CWA 溫度預報應用 (數據庫直連)")
    st.caption("數據直接從 CWA 獲取並儲存到本地 SQLite 後再讀取展示。")

    # 1. 初始化和爬蟲控制區
    st.sidebar.header("Data Control")
    api_key_help = "Get your free API key from the [CWA Open Data Platform](https://opendata.cwa.gov.tw/user/authkey)."
    api_key = st.sidebar.text_input(
        "Enter CWA API Key",
        value='CWA-F1411072-444D-4D41-B919-FA689356B3E7', # 使用您提供的範例 Key
        help=api_key_help
    )
    
    # 確保資料庫表存在
    init_db() 

    if st.sidebar.button("⬇️ Crawl and Update Database"):
        if api_key:
            with st.spinner("Crawling CWA API and saving to database..."):
                result_msg = crawl_and_save(api_key)
                if result_msg.startswith("✅"):
                    st.sidebar.success(result_msg)
                else:
                    st.sidebar.error(result_msg)
        else:
            st.sidebar.warning("Please enter the API key.")

    # 2. 數據展示區
    st.markdown("---")
    st.header("📈 預報趨勢圖與數據")
    
    # 獲取資料庫中的所有地點供選擇
    try:
        conn = sqlite3.connect(DB_NAME)
        locations = pd.read_sql_query("SELECT DISTINCT location FROM daily_temperature", conn)['location'].tolist()
        conn.close()
    except sqlite3.Error:
        locations = []
        
    if not locations:
        st.warning("No data found in the database. Please input your key and click 'Crawl and Update Database'.")
        return

    # 地點選擇器
    selected_location = st.selectbox("Select a location to view forecast:", sorted(locations))
    
    if selected_location:
        df_forecast = get_data_from_db(selected_location)

        if not df_forecast.empty:
            st.subheader(f"7-Day Temperature Trend for {selected_location}")
            
            # 繪製圖表
            df_chart = df_forecast.rename(columns={'max_temp': '最高溫 (°C)', 'min_temp': '最低溫 (°C)'})
            df_chart = df_chart.set_index('date')
            
            st.line_chart(df_chart) # 
            
            st.subheader("Raw Forecast Data")
            st.dataframe(df_forecast, use_container_width=True)
            
        else:
            st.warning(f"No forecast data available for {selected_location}.")


if __name__ == "__main__":
    main()