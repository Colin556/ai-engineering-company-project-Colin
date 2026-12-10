"""
Unit tests for sales forecasting pipeline.

Tests verify:
1. Train/test split respects 8-year / 2-year boundary
2. No data leakage between training and test sets
3. Date ranges are as expected
4. Features are properly created
"""

import pytest
import pandas as pd
import numpy as np
from pathlib import Path
from datetime import datetime, timedelta

# Add parent directory to path for imports
import sys
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from pipelines.sales_forecasting import SalesForecastingPipeline


class TestSalesForecasting:
    """Test suite for sales forecasting pipeline."""

    @pytest.fixture
    def pipeline(self):
        """Create a pipeline instance for testing."""
        return SalesForecastingPipeline('data/raw/brasaland_sales.csv')

    @pytest.fixture
    def prepared_pipeline(self, pipeline):
        """Create a fully prepared pipeline with features and splits."""
        pipeline.load_data()
        pipeline.create_features()
        pipeline.train_test_split()
        return pipeline

    def test_data_loads_successfully(self, pipeline):
        """Test that data loads without errors."""
        pipeline.load_data()
        assert pipeline.df is not None
        assert len(pipeline.df) > 0
        assert 'date' in pipeline.df.columns
        assert 'sales' in pipeline.df.columns

    def test_data_date_range(self, pipeline):
        """Test that data spans 10 years."""
        pipeline.load_data()
        min_date = pipeline.df['date'].min()
        max_date = pipeline.df['date'].max()
        years_span = (max_date - min_date).days / 365.25
        assert years_span >= 9, "Data should span at least 9 years"

    def test_train_test_split_8_2_years(self, prepared_pipeline):
        """
        Test train/test split respects 8-year / 2-year boundary.
        
        CRITICAL: This test ensures no data leakage.
        - Training: 96 months (8 years)
        - Testing: ≥24 months (2 years)
        """
        # Check sizes
        assert len(prepared_pipeline.X_train) == 96, \
            "Training set must have exactly 96 months (8 years)"
        assert len(prepared_pipeline.X_test) >= 24, \
            "Test set must have at least 24 months (2 years)"

        # Check split dates
        train_dates = prepared_pipeline.df.iloc[:96]['date']
        test_dates = prepared_pipeline.df.iloc[96:]['date']

        train_max = train_dates.max()
        test_min = test_dates.min()

        # Verify no overlap
        assert train_max < test_min, "Training and test sets must not overlap"

        print(f"\n✓ Train/Test Split Verified:")
        print(f"  Training: {train_dates.min().date()} to {train_max.date()} ({len(train_dates)} months)")
        print(f"  Testing:  {test_min.date()} to {test_dates.max().date()} ({len(test_dates)} months)")

    def test_no_data_leakage(self, prepared_pipeline):
        """
        Test that test data does not appear in training data.
        
        This is the fundamental guarantee for a valid train/test split.
        No temporal data from the test set should be used during training.
        """
        train_dates = prepared_pipeline.df.iloc[:96]['date']
        test_dates = prepared_pipeline.df.iloc[96:]['date']

        # Verify complete separation
        train_set = set(train_dates)
        test_set = set(test_dates)
        overlap = train_set.intersection(test_set)

        assert len(overlap) == 0, f"Data leakage detected: {len(overlap)} dates appear in both sets"

        print("✓ No data leakage detected")

    def test_training_data_before_2022(self, prepared_pipeline):
        """Test that training data ends before 2022."""
        train_dates = prepared_pipeline.df.iloc[:96]['date']
        last_train_date = train_dates.max()

        # Training should end before 2022
        assert last_train_date.year < 2022, \
            f"Training data must end before 2022, but ends at {last_train_date.date()}"

        print(f"✓ Training data ends at {last_train_date.date()}")

    def test_test_data_starts_after_training_cutoff(self, prepared_pipeline):
        """Test that test data starts after training cutoff (8 years)."""
        train_dates = prepared_pipeline.df.iloc[:96]['date']
        test_dates = prepared_pipeline.df.iloc[96:]['date']

        last_train_date = train_dates.max()
        first_test_date = test_dates.min()

        # Test should start after training ends
        assert first_test_date > last_train_date, \
            f"Test data must start after training ends at {last_train_date.date()}"

        print(f"✓ Test data starts at {first_test_date.date()} (after training ends at {last_train_date.date()})")

    def test_features_created(self, prepared_pipeline):
        """Test that features are properly created."""
        required_features = [
            'year', 'month', 'quarter', 'day_of_year',
            'month_sin', 'month_cos', 'trend',
            'sales_lag_1', 'sales_lag_3', 'sales_ma_3', 'sales_ma_6'
        ]

        for feature in required_features:
            assert feature in prepared_pipeline.df.columns, \
                f"Feature '{feature}' not created"

        assert len(prepared_pipeline.feature_cols) == len(required_features), \
            "Not all required features created"

        print(f"✓ All {len(required_features)} features created successfully")

    def test_no_nan_in_training_data(self, prepared_pipeline):
        """Test that training data has no NaN values."""
        X_train_df = pd.DataFrame(prepared_pipeline.X_train, columns=prepared_pipeline.feature_cols)
        y_train_df = pd.Series(prepared_pipeline.y_train)

        assert not X_train_df.isna().any().any(), \
            "NaN values found in training features"
        assert not y_train_df.isna().any(), \
            "NaN values found in training target"

        print("✓ No NaN values in training data")

    def test_no_nan_in_test_data(self, prepared_pipeline):
        """Test that test data has no NaN values."""
        X_test_df = pd.DataFrame(prepared_pipeline.X_test, columns=prepared_pipeline.feature_cols)
        y_test_df = pd.Series(prepared_pipeline.y_test)

        assert not X_test_df.isna().any().any(), \
            "NaN values found in test features"
        assert not y_test_df.isna().any(), \
            "NaN values found in test target"

        print("✓ No NaN values in test data")

    def test_sales_values_positive(self, pipeline):
        """Test that all sales values are positive."""
        pipeline.load_data()
        assert (pipeline.df['sales'] > 0).all(), \
            "All sales values must be positive"

        print("✓ All sales values are positive")

    def test_temporal_ordering(self, pipeline):
        """Test that data is sorted by date."""
        pipeline.load_data()
        dates = pipeline.df['date'].values
        assert all(dates[i] <= dates[i + 1] for i in range(len(dates) - 1)), \
            "Data must be sorted by date"

        print("✓ Data is properly sorted by date")

    def test_data_shape_consistency(self, prepared_pipeline):
        """Test that X and y shapes match."""
        assert len(prepared_pipeline.X_train) == len(prepared_pipeline.y_train), \
            "Training X and y must have same length"
        assert len(prepared_pipeline.X_test) == len(prepared_pipeline.y_test), \
            "Test X and y must have same length"

        print("✓ Data shapes are consistent")


if __name__ == '__main__':
    # Run tests with verbose output
    pytest.main([__file__, '-v', '-s'])
