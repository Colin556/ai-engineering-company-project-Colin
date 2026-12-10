"""
Formal Technical Evaluation of Sales Forecasting Model

Evaluates the trained Random Forest model for:
1. Bias/Variance diagnosis (underfitting, overfitting, well-fitted)
2. Stability across data portions (time-aware cross-validation)
3. Specific corrective actions based on diagnosis

This module implements:
- Learning curves (training vs validation error across dataset sizes)
- Temporal cross-validation with TimeSeriesSplit (preserves chronological order)
- MAE/RMSE metrics with business justification
- Technical report generation with diagnosis and recommendations
"""

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import seaborn as sns
from pathlib import Path
from sklearn.model_selection import TimeSeriesSplit
from sklearn.ensemble import RandomForestRegressor
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import mean_absolute_error, mean_squared_error
import sys

sys.path.insert(0, str(Path(__file__).parent.parent))
from pipelines.sales_forecasting import SalesForecastingPipeline


class ModelEvaluator:
    """Technical evaluator for regression model bias/variance analysis."""

    def __init__(self, model_path: str = 'data/raw/brasaland_sales.csv'):
        """Initialize evaluator with data."""
        self.pipeline = SalesForecastingPipeline(model_path)
        self.scaler = StandardScaler()
        self.model = None
        
        # Evaluation results
        self.learning_curve_data = {}
        self.cv_results = {}
        self.diagnosis = None

    def prepare_data(self):
        """Load and prepare data."""
        self.pipeline.load_data()
        self.pipeline.create_features()
        self.pipeline.train_test_split()
        self.pipeline.scale_features()
        
        # Keep copies for temporal CV
        self.X = self.pipeline.X_train
        self.y = self.pipeline.y_train
        self.feature_cols = self.pipeline.feature_cols

    def compute_learning_curve(self, train_sizes_pct=None, cv_folds=5):
        """
        Compute learning curve: training vs validation error across dataset sizes.
        
        Args:
            train_sizes_pct: list of training set percentages (default: 20% to 100%)
            cv_folds: number of cross-validation folds
        
        Returns:
            Dict with training/validation errors and standard deviations
        """
        if train_sizes_pct is None:
            train_sizes_pct = [0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0]
        
        print("\n" + "=" * 70)
        print("LEARNING CURVE ANALYSIS")
        print("=" * 70)
        print(f"Full training set size: {len(self.X)} samples")
        print(f"Cross-validation folds: {cv_folds}")
        print(f"Train sizes: {train_sizes_pct}")
        
        tscv = TimeSeriesSplit(n_splits=cv_folds)
        
        train_mae_means = []
        train_mae_stds = []
        val_mae_means = []
        val_mae_stds = []
        
        train_rmse_means = []
        train_rmse_stds = []
        val_rmse_means = []
        val_rmse_stds = []
        
        train_sizes_abs = []
        
        for pct in train_sizes_pct:
            train_mae_fold = []
            val_mae_fold = []
            train_rmse_fold = []
            val_rmse_fold = []
            
            fold_num = 0
            for train_idx, val_idx in tscv.split(self.X):
                fold_num += 1
                
                # Get fold data
                X_fold_train = self.X[train_idx]
                X_fold_val = self.X[val_idx]
                y_fold_train = self.y[train_idx]
                y_fold_val = self.y[val_idx]
                
                # Use only specified percentage of training data
                n_train = int(len(X_fold_train) * pct)
                X_train_subset = X_fold_train[:n_train]
                y_train_subset = y_fold_train[:n_train]
                
                # Train model on subset
                model = RandomForestRegressor(
                    n_estimators=100,
                    max_depth=15,
                    min_samples_split=5,
                    min_samples_leaf=2,
                    random_state=42,
                    n_jobs=-1
                )
                model.fit(X_train_subset, y_train_subset)
                
                # Predict on training and validation
                y_train_pred = model.predict(X_train_subset)
                y_val_pred = model.predict(X_fold_val)
                
                # Compute metrics
                train_mae = mean_absolute_error(y_train_subset, y_train_pred)
                val_mae = mean_absolute_error(y_fold_val, y_val_pred)
                train_rmse = np.sqrt(mean_squared_error(y_train_subset, y_train_pred))
                val_rmse = np.sqrt(mean_squared_error(y_fold_val, y_val_pred))
                
                train_mae_fold.append(train_mae)
                val_mae_fold.append(val_mae)
                train_rmse_fold.append(train_rmse)
                val_rmse_fold.append(val_rmse)
            
            # Aggregate across folds
            train_mae_means.append(np.mean(train_mae_fold))
            train_mae_stds.append(np.std(train_mae_fold))
            val_mae_means.append(np.mean(val_mae_fold))
            val_mae_stds.append(np.std(val_mae_fold))
            
            train_rmse_means.append(np.mean(train_rmse_fold))
            train_rmse_stds.append(np.std(train_rmse_fold))
            val_rmse_means.append(np.mean(val_rmse_fold))
            val_rmse_stds.append(np.std(val_rmse_fold))
            
            train_sizes_abs.append(int(len(self.X) * pct))
            
            print(f"\nTrain Size: {train_sizes_abs[-1]:3d} samples ({pct:4.0%})")
            print(f"  MAE:  Train {train_mae_means[-1]:7.0f} ± {train_mae_stds[-1]:5.0f}  |  "
                  f"Val {val_mae_means[-1]:7.0f} ± {val_mae_stds[-1]:5.0f}")
            print(f"  RMSE: Train {train_rmse_means[-1]:7.0f} ± {train_rmse_stds[-1]:5.0f}  |  "
                  f"Val {val_rmse_means[-1]:7.0f} ± {val_rmse_stds[-1]:5.0f}")
        
        self.learning_curve_data = {
            'train_sizes': np.array(train_sizes_abs),
            'train_mae': np.array(train_mae_means),
            'train_mae_std': np.array(train_mae_stds),
            'val_mae': np.array(val_mae_means),
            'val_mae_std': np.array(val_mae_stds),
            'train_rmse': np.array(train_rmse_means),
            'train_rmse_std': np.array(train_rmse_stds),
            'val_rmse': np.array(val_rmse_means),
            'val_rmse_std': np.array(val_rmse_stds)
        }
        
        return self.learning_curve_data

    def temporal_cross_validation(self, n_splits=5):
        """
        Evaluate model using time-aware cross-validation.
        
        Preserves chronological order: no test fold mixes with earlier training.
        Each fold's training data is strictly before its validation data.
        
        Args:
            n_splits: Number of time series splits
        
        Returns:
            Dict with cross-validation results (MAE, RMSE by fold)
        """
        print("\n" + "=" * 70)
        print("TEMPORAL CROSS-VALIDATION ANALYSIS")
        print("=" * 70)
        print(f"Strategy: TimeSeriesSplit with {n_splits} folds")
        print(f"Guarantee: Chronological order preserved, no look-ahead bias\n")
        
        tscv = TimeSeriesSplit(n_splits=n_splits)
        
        fold_results = []
        all_dates_in_order = self.pipeline.df.iloc[:96]['date'].values
        
        fold_num = 0
        for train_idx, val_idx in tscv.split(self.X):
            fold_num += 1
            
            # Verify chronological order: last training index < first validation index
            last_train_idx = train_idx[-1]
            first_val_idx = val_idx[0]
            assert last_train_idx < first_val_idx, \
                f"Chronological order violated: last_train={last_train_idx} >= first_val={first_val_idx}"
            
            X_train = self.X[train_idx]
            X_val = self.X[val_idx]
            y_train = self.y[train_idx]
            y_val = self.y[val_idx]
            
            # Train model
            model = RandomForestRegressor(
                n_estimators=100,
                max_depth=15,
                min_samples_split=5,
                min_samples_leaf=2,
                random_state=42,
                n_jobs=-1
            )
            model.fit(X_train, y_train)
            
            # Predict
            y_train_pred = model.predict(X_train)
            y_val_pred = model.predict(X_val)
            
            # Compute metrics
            train_mae = mean_absolute_error(y_train, y_train_pred)
            val_mae = mean_absolute_error(y_val, y_val_pred)
            train_rmse = np.sqrt(mean_squared_error(y_train, y_train_pred))
            val_rmse = np.sqrt(mean_squared_error(y_val, y_val_pred))
            
            train_dates_range = f"{pd.Timestamp(all_dates_in_order[train_idx[0]]).date()} to {pd.Timestamp(all_dates_in_order[train_idx[-1]]).date()}"
            val_dates_range = f"{pd.Timestamp(all_dates_in_order[val_idx[0]]).date()} to {pd.Timestamp(all_dates_in_order[val_idx[-1]]).date()}"
            
            fold_results.append({
                'fold': fold_num,
                'train_samples': len(train_idx),
                'val_samples': len(val_idx),
                'train_mae': train_mae,
                'val_mae': val_mae,
                'train_rmse': train_rmse,
                'val_rmse': val_rmse,
                'train_dates': train_dates_range,
                'val_dates': val_dates_range,
                'gap': first_val_idx - last_train_idx
            })
            
            print(f"Fold {fold_num}: {len(train_idx)} train | {len(val_idx)} val")
            print(f"  Train: {train_dates_range}")
            print(f"  Val:   {val_dates_range}")
            print(f"  MAE:  Train={train_mae:7.0f}  Val={val_mae:7.0f}  "
                  f"(Gap: {val_mae - train_mae:+7.0f})")
            print(f"  RMSE: Train={train_rmse:7.0f}  Val={val_rmse:7.0f}  "
                  f"(Gap: {val_rmse - train_rmse:+7.0f})\n")
        
        # Compute aggregates
        df_results = pd.DataFrame(fold_results)
        
        print("-" * 70)
        print("CROSS-VALIDATION AGGREGATES")
        print("-" * 70)
        print(f"MAE   (Train): {df_results['train_mae'].mean():7.0f} ± {df_results['train_mae'].std():5.0f}")
        print(f"MAE   (Val):   {df_results['val_mae'].mean():7.0f} ± {df_results['val_mae'].std():5.0f}")
        print(f"MAE Gap:       {(df_results['val_mae'] - df_results['train_mae']).mean():+7.0f}")
        print()
        print(f"RMSE  (Train): {df_results['train_rmse'].mean():7.0f} ± {df_results['train_rmse'].std():5.0f}")
        print(f"RMSE  (Val):   {df_results['val_rmse'].mean():7.0f} ± {df_results['val_rmse'].std():5.0f}")
        print(f"RMSE Gap:      {(df_results['val_rmse'] - df_results['train_rmse']).mean():+7.0f}")
        
        self.cv_results = df_results
        return df_results

    def diagnose_model(self):
        """
        Diagnose model using learning curves and cross-validation results.
        
        Returns:
            Dict with diagnosis classification and evidence
        """
        print("\n" + "=" * 70)
        print("DIAGNOSIS: Underfitting, Overfitting, or Well-Fitted?")
        print("=" * 70)
        
        # Extract metrics
        final_train_mae = self.learning_curve_data['train_mae'][-1]
        final_val_mae = self.learning_curve_data['val_mae'][-1]
        mae_gap = final_val_mae - final_train_mae
        
        cv_train_mae = self.cv_results['train_mae'].mean()
        cv_val_mae = self.cv_results['val_mae'].mean()
        cv_mae_gap = cv_val_mae - cv_train_mae
        
        # Average sales for context
        avg_sales = self.pipeline.y_train.mean()
        
        print(f"\nData Point Summary:")
        print(f"  Average sales (target scale): ${avg_sales:,.0f}")
        print(f"  Learning curve final train MAE: ${final_train_mae:,.0f} ({final_train_mae/avg_sales*100:.1f}%)")
        print(f"  Learning curve final val MAE:   ${final_val_mae:,.0f} ({final_val_mae/avg_sales*100:.1f}%)")
        print(f"  Learning curve MAE gap:         ${mae_gap:+,.0f}")
        print(f"\n  Cross-validation train MAE:     ${cv_train_mae:,.0f}")
        print(f"  Cross-validation val MAE:       ${cv_val_mae:,.0f}")
        print(f"  Cross-validation MAE gap:       ${cv_mae_gap:+,.0f}")
        
        # Diagnosis logic
        diagnosis_text = ""
        classification = ""
        
        # Check for convergence of learning curves
        train_mae_trend = self.learning_curve_data['train_mae'][-3:]
        val_mae_trend = self.learning_curve_data['val_mae'][-3:]
        
        train_stable = np.std(train_mae_trend) < 0.1 * np.mean(train_mae_trend)
        val_stable = np.std(val_mae_trend) < 0.1 * np.mean(val_mae_trend)
        
        gap_pct = (mae_gap / cv_train_mae) * 100 if cv_train_mae > 0 else 0
        
        # Classification logic
        if final_train_mae > avg_sales * 0.15 and final_val_mae > avg_sales * 0.15:
            # Both high error
            classification = "UNDERFITTING"
            diagnosis_text = (
                "Both training and validation errors are HIGH and converging at a high level.\n"
                "Model fails to capture sales patterns even on training data.\n"
                "The model is underfitting."
            )
        elif gap_pct > 50 and final_val_mae > 1.5 * final_train_mae:
            # Wide persistent gap
            classification = "OVERFITTING"
            diagnosis_text = (
                "Validation error significantly exceeds training error (wide gap).\n"
                f"Gap is {gap_pct:.0f}% of training MAE.\n"
                "Model memorizes training noise and fails to generalize."
            )
        elif train_stable and val_stable and mae_gap < 0.3 * cv_train_mae:
            # Both converged, close gap
            classification = "WELL-FITTED"
            diagnosis_text = (
                "Both training and validation errors converge at reasonable levels.\n"
                f"Gap is only {gap_pct:.0f}% of training error (acceptable).\n"
                "Model generalizes adequately to unseen data."
            )
        else:
            classification = "INDETERMINATE"
            diagnosis_text = (
                "Model shows mixed signals. Requires detailed investigation.\n"
                "See metrics table above for detailed fold-by-fold breakdown."
            )
        
        print(f"\n{'=' * 70}")
        print(f"CLASSIFICATION: {classification}")
        print(f"{'=' * 70}")
        print(diagnosis_text)
        
        self.diagnosis = {
            'classification': classification,
            'details': diagnosis_text,
            'train_mae': final_train_mae,
            'val_mae': final_val_mae,
            'mae_gap': mae_gap,
            'gap_pct': gap_pct,
            'cv_train_mae': cv_train_mae,
            'cv_val_mae': cv_val_mae,
            'train_stable': train_stable,
            'val_stable': val_stable
        }
        
        return self.diagnosis

    def visualize_learning_curve(self, output_path: str = 'data/eval/learning_curve.png'):
        """Create learning curve visualization."""
        fig, axes = plt.subplots(1, 2, figsize=(14, 5))
        fig.suptitle('Learning Curves: Model Diagnosis', fontsize=14, fontweight='bold')
        
        # Plot MAE
        ax = axes[0]
        ax.plot(self.learning_curve_data['train_sizes'],
                self.learning_curve_data['train_mae'],
                'o-', label='Training MAE', linewidth=2, markersize=6)
        ax.fill_between(self.learning_curve_data['train_sizes'],
                        self.learning_curve_data['train_mae'] - self.learning_curve_data['train_mae_std'],
                        self.learning_curve_data['train_mae'] + self.learning_curve_data['train_mae_std'],
                        alpha=0.2)
        
        ax.plot(self.learning_curve_data['train_sizes'],
                self.learning_curve_data['val_mae'],
                's--', label='Validation MAE', linewidth=2, markersize=5)
        ax.fill_between(self.learning_curve_data['train_sizes'],
                        self.learning_curve_data['val_mae'] - self.learning_curve_data['val_mae_std'],
                        self.learning_curve_data['val_mae'] + self.learning_curve_data['val_mae_std'],
                        alpha=0.2)
        
        ax.set_xlabel('Training Set Size (samples)', fontsize=11)
        ax.set_ylabel('Mean Absolute Error (USD)', fontsize=11)
        ax.set_title('MAE Learning Curve', fontsize=12, fontweight='bold')
        ax.legend(loc='best')
        ax.grid(True, alpha=0.3)
        ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda x, p: f'${x/1e3:.0f}k'))
        
        # Plot RMSE
        ax = axes[1]
        ax.plot(self.learning_curve_data['train_sizes'],
                self.learning_curve_data['train_rmse'],
                'o-', label='Training RMSE', linewidth=2, markersize=6)
        ax.fill_between(self.learning_curve_data['train_sizes'],
                        self.learning_curve_data['train_rmse'] - self.learning_curve_data['train_rmse_std'],
                        self.learning_curve_data['train_rmse'] + self.learning_curve_data['train_rmse_std'],
                        alpha=0.2)
        
        ax.plot(self.learning_curve_data['train_sizes'],
                self.learning_curve_data['val_rmse'],
                's--', label='Validation RMSE', linewidth=2, markersize=5)
        ax.fill_between(self.learning_curve_data['train_sizes'],
                        self.learning_curve_data['val_rmse'] - self.learning_curve_data['train_rmse_std'],
                        self.learning_curve_data['val_rmse'] + self.learning_curve_data['train_rmse_std'],
                        alpha=0.2)
        
        ax.set_xlabel('Training Set Size (samples)', fontsize=11)
        ax.set_ylabel('Root Mean Squared Error (USD)', fontsize=11)
        ax.set_title('RMSE Learning Curve', fontsize=12, fontweight='bold')
        ax.legend(loc='best')
        ax.grid(True, alpha=0.3)
        ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda x, p: f'${x/1e3:.0f}k'))
        
        plt.tight_layout()
        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        plt.savefig(output_path, dpi=100, bbox_inches='tight')
        print(f"\n✓ Learning curve saved to {output_path}")
        plt.close()

    def run(self):
        """Execute full evaluation."""
        print("\n" + "=" * 70)
        print("MODEL EVALUATION: BIAS/VARIANCE ANALYSIS")
        print("=" * 70)
        
        self.prepare_data()
        self.compute_learning_curve()
        self.temporal_cross_validation(n_splits=5)
        self.diagnose_model()
        self.visualize_learning_curve()
        
        return self.diagnosis


if __name__ == '__main__':
    evaluator = ModelEvaluator()
    evaluator.run()
