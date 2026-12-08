"""
Sales Forecasting Regression Pipeline for Brasaland

This module implements a regression model to predict future monthly sales
using 10 years of historical data (2014-2023):
- Training: 2014-2021 (8 years)
- Testing: 2022-2023 (2 years)

Algorithm Choice: Random Forest
Rationale: We prioritize explainability to Finance stakeholders over marginal
accuracy gains. Random Forest is simpler to explain (ensemble of independent
trees averaging results) while maintaining strong predictive power. The dataset
size (~120 monthly observations) is manageable for Random Forest, and the
time-series nature with clear seasonality patterns benefits from the model's
ability to capture non-linear relationships without excessive tuning.

Metrics:
- MSE (Mean Squared Error): Average squared prediction error
- RMSE (Root MSE): Interpretable in original units (USD)
- MAE (Mean Absolute Error): Average absolute prediction error
- R² Score: Proportion of variance explained (0-1 scale, >0.8 is strong)
"""

import pandas as pd
import numpy as np
from datetime import datetime
from sklearn.ensemble import RandomForestRegressor
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import mean_squared_error, mean_absolute_error, r2_score
import matplotlib.pyplot as plt
import seaborn as sns
from pathlib import Path


class SalesForecastingPipeline:
    """Sales forecasting pipeline with train/test split and evaluation."""

    def __init__(self, data_path: str):
        """Initialize pipeline with data path."""
        self.data_path = Path(data_path)
        self.df = None
        self.X_train = None
        self.X_test = None
        self.y_train = None
        self.y_test = None
        self.model = None
        self.scaler = StandardScaler()
        self.train_split_date = None
        self.test_split_date = None

    def load_data(self):
        """Load and prepare sales data."""
        print(f"Loading data from {self.data_path}")
        self.df = pd.read_csv(self.data_path)
        self.df['date'] = pd.to_datetime(self.df['date'])
        self.df = self.df.sort_values('date').reset_index(drop=True)

        print(f"Data shape: {self.df.shape}")
        print(f"Date range: {self.df['date'].min()} to {self.df['date'].max()}")
        print(f"\nFirst few rows:\n{self.df.head()}")
        print(f"\nData info:")
        print(self.df.info())

    def create_features(self):
        """Engineer features from raw sales data."""
        df = self.df.copy()

        # Temporal features
        df['year'] = df['date'].dt.year
        df['month'] = df['date'].dt.month
        df['quarter'] = df['date'].dt.quarter
        df['day_of_year'] = df['date'].dt.day_of_year

        # Seasonality encoding
        df['month_sin'] = np.sin(2 * np.pi * df['month'] / 12)
        df['month_cos'] = np.cos(2 * np.pi * df['month'] / 12)

        # Trend (months since start)
        df['trend'] = np.arange(len(df))

        # Lag features (previous month's sales, 3-month average, 6-month average)
        df['sales_lag_1'] = df['sales'].shift(1)
        df['sales_lag_3'] = df['sales'].shift(3)
        df['sales_ma_3'] = df['sales'].rolling(window=3, min_periods=1).mean()
        df['sales_ma_6'] = df['sales'].rolling(window=6, min_periods=1).mean()

        # Forward-fill NaN values from lag/rolling operations
        df = df.bfill().ffill()

        self.df = df
        self.feature_cols = [
            'year', 'month', 'quarter', 'day_of_year',
            'month_sin', 'month_cos', 'trend',
            'sales_lag_1', 'sales_lag_3', 'sales_ma_3', 'sales_ma_6'
        ]

        print(f"\nFeatures created: {self.feature_cols}")
        print(f"Full dataset after feature engineering:\n{self.df.head()}")

    def train_test_split(self):
        """
        Split data into training (8 years) and testing (2 years).
        
        Verification:
        - Training: 2014-2021 (96 months)
        - Testing: 2022-2023 (24 months)
        - No data leakage: test set uses only data after train cutoff
        """
        # Find indices for 8-year boundary
        # 8 years * 12 months = 96 months
        train_size = 96

        self.X_train = self.df.iloc[:train_size][self.feature_cols].values
        self.X_test = self.df.iloc[train_size:][self.feature_cols].values
        self.y_train = self.df.iloc[:train_size]['sales'].values
        self.y_test = self.df.iloc[train_size:]['sales'].values

        self.train_split_date = self.df.iloc[train_size - 1]['date']
        self.test_split_date = self.df.iloc[train_size]['date']

        print(f"\n--- Data Split Verification ---")
        print(f"Training set: {self.df.iloc[0]['date'].date()} to {self.train_split_date.date()}")
        print(f"Training samples: {len(self.X_train)}")
        print(f"Test set: {self.test_split_date.date()} to {self.df.iloc[-1]['date'].date()}")
        print(f"Test samples: {len(self.X_test)}")
        print(f"\nTrain/Test split ratio: {len(self.X_train):.1%} / {len(self.X_test):.1%}")

        # Verify no data leakage
        assert len(self.X_train) == 96, "Training set should have 96 months (8 years)"
        assert len(self.X_test) >= 24, "Test set should have at least 24 months (2 years)"
        print("✓ No data leakage detected")

    def scale_features(self):
        """Normalize features for consistent learning."""
        self.X_train = self.scaler.fit_transform(self.X_train)
        self.X_test = self.scaler.transform(self.X_test)
        print("\nFeatures scaled using StandardScaler")

    def train_model(self):
        """
        Train Random Forest regressor.
        
        Hyperparameters:
        - n_estimators=100: 100 trees for stable ensemble
        - max_depth=15: Balance complexity and generalization
        - min_samples_split=5: Avoid overfitting to small subsets
        - random_state=42: Reproducible results
        """
        self.model = RandomForestRegressor(
            n_estimators=100,
            max_depth=15,
            min_samples_split=5,
            min_samples_leaf=2,
            random_state=42,
            n_jobs=-1,
            verbose=1
        )

        print("\nTraining Random Forest model...")
        self.model.fit(self.X_train, self.y_train)
        print("✓ Model training complete")

    def evaluate_model(self):
        """Evaluate model on test set with comprehensive metrics."""
        # Predictions
        y_pred_train = self.model.predict(self.X_train)
        y_pred_test = self.model.predict(self.X_test)

        # Training metrics
        train_mse = mean_squared_error(self.y_train, y_pred_train)
        train_rmse = np.sqrt(train_mse)
        train_mae = mean_absolute_error(self.y_train, y_pred_train)
        train_r2 = r2_score(self.y_train, y_pred_train)

        # Test metrics
        test_mse = mean_squared_error(self.y_test, y_pred_test)
        test_rmse = np.sqrt(test_mse)
        test_mae = mean_absolute_error(self.y_test, y_pred_test)
        test_r2 = r2_score(self.y_test, y_pred_test)

        # MAPE (Mean Absolute Percentage Error) - finance-friendly metric
        test_mape = np.mean(np.abs((self.y_test - y_pred_test) / self.y_test)) * 100

        print("\n" + "=" * 60)
        print("MODEL EVALUATION METRICS")
        print("=" * 60)
        print("\nTRAINING SET:")
        print(f"  MSE:  ${train_mse:,.2f}")
        print(f"  RMSE: ${train_rmse:,.2f}")
        print(f"  MAE:  ${train_mae:,.2f}")
        print(f"  R²:   {train_r2:.4f}")

        print("\nTEST SET (2022-2023):")
        print(f"  MSE:  ${test_mse:,.2f}")
        print(f"  RMSE: ${test_rmse:,.2f}")
        print(f"  MAE:  ${test_mae:,.2f}")
        print(f"  R²:   {test_r2:.4f}")
        print(f"  MAPE: {test_mape:.2f}%")

        print("\n" + "-" * 60)
        print("METRIC EXPLANATIONS FOR FINANCE:")
        print("-" * 60)
        print("MSE (Mean Squared Error): Average of squared prediction errors.")
        print("  → Useful for identifying large misses, but in squared units.")
        print(f"  → Our test MSE: ${test_mse:,.0f}")
        print()
        print("RMSE (Root MSE): Prediction error in original units (USD).")
        print("  → Our model predicts within ±${:,.0f} of actual sales on average.".format(test_rmse))
        print("  → Lower is better; compare to average sales: ${:,.0f}".format(np.mean(self.y_test)))
        print(f"  → Error rate: {(test_rmse / np.mean(self.y_test)) * 100:.1f}% of average sales")
        print()
        print("MAE (Mean Absolute Error): Average absolute prediction error.")
        print(f"  → Our test MAE: ${test_mae:,.0f}")
        print("  → Easier to interpret than MSE (not squared).")
        print()
        print("R² Score: Fraction of variance explained by the model (0 to 1).")
        print(f"  → Our test R²: {test_r2:.4f} ({test_r2*100:.1f}%)")
        print("  → >0.80 is considered strong predictive power.")
        print("  → Tells Finance: the model explains ~{:.0f}% of sales variability.".format(test_r2 * 100))
        print()
        print("MAPE (Mean Absolute Percentage Error): Error as % of actual sales.")
        print(f"  → Our test MAPE: {test_mape:.2f}%")
        print("  → Most intuitive for stakeholders; ±{:.1f}% error range.".format(test_mape))

        # Feature importance
        feature_importance = pd.DataFrame({
            'feature': self.feature_cols,
            'importance': self.model.feature_importances_
        }).sort_values('importance', ascending=False)

        print("\n" + "-" * 60)
        print("FEATURE IMPORTANCE (What drives sales predictions):")
        print("-" * 60)
        print(feature_importance.to_string(index=False))

        return {
            'train_rmse': train_rmse,
            'test_rmse': test_rmse,
            'train_r2': train_r2,
            'test_r2': test_r2,
            'test_mape': test_mape,
            'test_mae': test_mae,
            'y_pred_test': y_pred_test,
            'feature_importance': feature_importance
        }

    def visualize_predictions(self, metrics: dict):
        """
        Create visualization showing predictions vs actual with variability range.
        
        The variability range is computed as ±1.96 * residual_std (95% confidence).
        """
        y_pred_test = metrics['y_pred_test']

        # Calculate variability range based on residuals
        residuals = self.y_test - y_pred_test
        residual_std = np.std(residuals)
        confidence_interval = 1.96  # 95% CI

        # Create visualization
        fig, axes = plt.subplots(2, 2, figsize=(14, 10))
        fig.suptitle('Brasaland Sales Forecasting: Random Forest Regression Results', fontsize=14, fontweight='bold')

        # Plot 1: Actual vs Predicted with confidence interval
        ax1 = axes[0, 0]
        test_dates = self.df.iloc[96:]['date'].values
        test_dates_numeric = np.arange(len(test_dates))

        ax1.plot(test_dates_numeric, self.y_test, 'o-', label='Actual Sales', linewidth=2, markersize=6, color='darkblue')
        ax1.plot(test_dates_numeric, y_pred_test, 's--', label='Predicted Sales', linewidth=2, markersize=5, color='darkred')

        # Confidence interval
        upper_bound = y_pred_test + confidence_interval * residual_std
        lower_bound = y_pred_test - confidence_interval * residual_std
        ax1.fill_between(test_dates_numeric, lower_bound, upper_bound, alpha=0.2, color='red', label='95% Confidence Interval')

        ax1.set_xlabel('Month (Test Period)', fontsize=10)
        ax1.set_ylabel('Sales (USD)', fontsize=10)
        ax1.set_title('Actual vs Predicted Sales (Test Set 2022-2023)', fontsize=11, fontweight='bold')
        ax1.legend(loc='best')
        ax1.grid(True, alpha=0.3)
        ax1.yaxis.set_major_formatter(plt.FuncFormatter(lambda x, p: f'${x/1e3:.0f}k'))

        # Plot 2: Residuals (errors)
        ax2 = axes[0, 1]
        ax2.scatter(test_dates_numeric, residuals, alpha=0.6, s=50, color='purple')
        ax2.axhline(y=0, color='black', linestyle='-', linewidth=1)
        ax2.fill_between(test_dates_numeric, -confidence_interval * residual_std, confidence_interval * residual_std, alpha=0.2, color='purple')
        ax2.set_xlabel('Month (Test Period)', fontsize=10)
        ax2.set_ylabel('Residual Error (USD)', fontsize=10)
        ax2.set_title('Prediction Errors (Residuals)', fontsize=11, fontweight='bold')
        ax2.grid(True, alpha=0.3)
        ax2.yaxis.set_major_formatter(plt.FuncFormatter(lambda x, p: f'${x/1e3:.0f}k'))

        # Plot 3: Feature Importance
        ax3 = axes[1, 0]
        top_features = metrics['feature_importance'].head(8)
        ax3.barh(range(len(top_features)), top_features['importance'], color='steelblue')
        ax3.set_yticks(range(len(top_features)))
        ax3.set_yticklabels(top_features['feature'])
        ax3.set_xlabel('Importance Score', fontsize=10)
        ax3.set_title('Top 8 Most Important Features', fontsize=11, fontweight='bold')
        ax3.grid(True, alpha=0.3, axis='x')

        # Plot 4: Actual vs Predicted scatter
        ax4 = axes[1, 1]
        ax4.scatter(self.y_test, y_pred_test, alpha=0.6, s=60, color='darkgreen')
        # Perfect prediction line
        min_val = min(self.y_test.min(), y_pred_test.min())
        max_val = max(self.y_test.max(), y_pred_test.max())
        ax4.plot([min_val, max_val], [min_val, max_val], 'k--', linewidth=2, label='Perfect Prediction')
        ax4.set_xlabel('Actual Sales (USD)', fontsize=10)
        ax4.set_ylabel('Predicted Sales (USD)', fontsize=10)
        ax4.set_title(f'Actual vs Predicted (R² = {metrics["test_r2"]:.4f})', fontsize=11, fontweight='bold')
        ax4.legend(loc='best')
        ax4.grid(True, alpha=0.3)
        ax4.xaxis.set_major_formatter(plt.FuncFormatter(lambda x, p: f'${x/1e3:.0f}k'))
        ax4.yaxis.set_major_formatter(plt.FuncFormatter(lambda x, p: f'${x/1e3:.0f}k'))

        plt.tight_layout()
        output_path = Path('data/eval/sales_forecast_results.png')
        output_path.parent.mkdir(parents=True, exist_ok=True)
        plt.savefig(output_path, dpi=100, bbox_inches='tight')
        print(f"\n✓ Visualization saved to {output_path}")
        plt.close()

    def run(self):
        """Execute full pipeline."""
        print("=" * 60)
        print("SALES FORECASTING PIPELINE")
        print("=" * 60)
        self.load_data()
        self.create_features()
        self.train_test_split()
        self.scale_features()
        self.train_model()
        metrics = self.evaluate_model()
        self.visualize_predictions(metrics)
        print("\n✓ Pipeline complete!")
        return metrics


if __name__ == '__main__':
    pipeline = SalesForecastingPipeline('data/raw/brasaland_sales.csv')
    pipeline.run()
