import os
import numpy as np
import matplotlib.pyplot as plt
import seaborn as sns

from imblearn.over_sampling import SMOTE
from sklearn.model_selection import train_test_split
from sklearn.metrics import classification_report, confusion_matrix

import tensorflow as tf
from tensorflow.keras import Sequential, Input, Model
from tensorflow.keras.layers import Conv2D, MaxPool2D, BatchNormalization, Dropout, Flatten, Dense, Multiply, Add
from tensorflow.keras.preprocessing.image import ImageDataGenerator # Import ImageDataGenerator
from tensorflow.keras.callbacks import EarlyStopping, Callback

# Config
IMG_SIZE = 224
IMAGE_SHAPE = (IMG_SIZE, IMG_SIZE, 3)
BATCH_SIZE = 32
EPOCHS = 100 # Can keep high due to EarlyStopping
RANDOM_SEED = 42

ALZ_DIR = "./Alzheimer_s Dataset Split/"
TUMOR_DIR = "./tumor-dataset/"

DATASETS = [
    {"name": "ADD", "base_dir": ALZ_DIR, "classes": ['NonDemented', 'VeryMildDemented', 'MildDemented', 'ModerateDemented']},
    {"name": "BTD", "base_dir": TUMOR_DIR, "classes": ['glioma', 'pituitary', 'notumor', 'meningioma']}
]

# Weights as tensors for Multiply (unchanged, as this is a choice for the ensemble)
w1 = tf.constant([[0.5] * 4], dtype=tf.float32) # Assuming 4 classes for both models
w2 = tf.constant([[0.5] * 4], dtype=tf.float32)

def construct_model1(act='elu'):
    return Sequential([
        Input(IMAGE_SHAPE),
        Conv2D(16,3,activation=act,padding='same'), MaxPool2D(),
        Conv2D(16,3,activation=act,padding='same'), Conv2D(16,3,activation=act,padding='same'),
        BatchNormalization(), MaxPool2D(),
        Conv2D(32,3,activation=act,padding='same'), Conv2D(32,3,activation=act,padding='same'),
        BatchNormalization(), MaxPool2D(),
        Conv2D(64,3,activation=act,padding='same'), Conv2D(64,3,activation=act,padding='same'),
        BatchNormalization(), MaxPool2D(),
        Conv2D(128,3,activation=act,padding='same'), Conv2D(128,3,activation=act,padding='same'),
        BatchNormalization(), MaxPool2D(),
        Dropout(0.2), Flatten(),
        Dense(512, activation=act), BatchNormalization(), Dropout(0.7),
        Dense(128, activation=act), BatchNormalization(), Dropout(0.5),
        Dense(32, activation=act), BatchNormalization(), Dropout(0.5),
        Dense(4, activation='softmax') # Ensure 4 classes match your task
    ])

def construct_model2(act='elu'):
    return Sequential([
        Input(IMAGE_SHAPE),
        Conv2D(16,3,activation=act,padding='same'), MaxPool2D(),
        Conv2D(16,3,activation=act,padding='same'), BatchNormalization(), MaxPool2D(),
        Conv2D(32,3,activation=act,padding='same'), BatchNormalization(), MaxPool2D(),
        Conv2D(64,3,activation=act,padding='same'), BatchNormalization(), MaxPool2D(),
        Conv2D(128,3,activation=act,padding='same'), BatchNormalization(), MaxPool2D(),
        Dropout(0.2), Flatten(),
        Dense(512, activation=act), BatchNormalization(), Dropout(0.7),
        Dense(128, activation=act), BatchNormalization(), Dropout(0.5),
        Dense(32, activation=act), BatchNormalization(), Dropout(0.5),
        Dense(4, activation='softmax') # Ensure 4 classes match your task
    ])

class SaveBestModel(Callback):
    def __init__(self, filepath):
        super().__init__()
        self.best_val_accuracy = 0.0
        self.filepath = filepath # Path to save the best model
        self.best_weights = None # Store weights, will set at end of training
        print(f"Initialized SaveBestModel for {filepath}")

    def on_epoch_end(self, epoch, logs=None):
        current_val_accuracy = logs.get('val_categorical_accuracy')
        if current_val_accuracy is not None and current_val_accuracy > self.best_val_accuracy:
            self.best_val_accuracy = current_val_accuracy
            self.best_weights = self.model.get_weights() # Save weights for best epoch
            print(f"  ? Epoch {epoch+1}: New best val accuracy: {self.best_val_accuracy:.4f}")

    def on_train_end(self, logs=None):
        if self.best_weights:
            # This ensures the model state is restored to the best performing epoch
            # just before saving, overriding EarlyStopping's restore_best_weights if needed,
            # and is critical if you save outside the callback.
            self.model.set_weights(self.best_weights)
            print(f"Restored model weights to best validation accuracy: {self.best_val_accuracy:.4f}")


# Train for each dataset
for ds in DATASETS:
    print(f"\n===== Training {ds['name']} =====")
    train_dir = os.path.join(ds['base_dir'], "train")

    # Load all images into memory first for SMOTE and splitting
    # It's generally better to load all at once if dataset fits memory for SMOTE.
    # Otherwise, you need to use a generator-based approach for SMOTE (more complex).
    print(f"Loading all training images for {ds['name']} from {train_dir}...")
    tmp_loader_for_full_data = ImageDataGenerator(rescale=1./255).flow_from_directory(
        train_dir, target_size=(IMG_SIZE, IMG_SIZE), batch_size=99999, # Load all samples
        class_mode='categorical', shuffle=False
    )
    X_full, y_full = next(tmp_loader_for_full_data)
    print(f"Loaded {X_full.shape[0]} samples for {ds['name']}.")

    # 1. Split data BEFORE SMOTE
    # Test set is 10% of total data
    X_tr_val, X_te, y_tr_val, y_te = train_test_split(
        X_full, y_full, test_size=0.1, random_state=RANDOM_SEED, stratify=y_full
    )
    # Validation set is 1/9th of train+val (approx 10% of total, 1/9 because 0.9*1/9 = 0.1)
    X_tr, X_val, y_tr, y_val = train_test_split(
        X_tr_val, y_tr_val, test_size=1/9, random_state=RANDOM_SEED, stratify=y_tr_val
    )

    print(f"Data split - Train: {X_tr.shape[0]}, Val: {X_val.shape[0]}, Test: {X_te.shape[0]}")

    # 2. Apply SMOTE ONLY to the training data
    print(f"Applying SMOTE to training data (initial shape: {X_tr.shape})...")
    X_flat_tr = X_tr.reshape(X_tr.shape[0], -1)
    y_lbl_tr = np.argmax(y_tr, axis=1)
    sm = SMOTE(random_state=RANDOM_SEED)
    X_sm_tr, y_sm_tr = sm.fit_resample(X_flat_tr, y_lbl_tr)
    X_sm_tr = X_sm_tr.reshape(-1, IMG_SIZE, IMG_SIZE, 3)
    y_sm_tr = tf.keras.utils.to_categorical(y_sm_tr, num_classes=len(ds["classes"]))
    print(f"SMOTE applied - New training data shape: {X_sm_tr.shape}")
    print(f"SMOTE applied - New training labels shape: {y_sm_tr.shape}")


    # 3. Setup ImageDataGenerator for Augmentation (ONLY for training data)
    train_datagen = ImageDataGenerator(
        rescale=1./255,
        rotation_range=20,
        width_shift_range=0.1,
        height_shift_range=0.1,
        shear_range=0.1,
        zoom_range=0.1,
        horizontal_flip=True,
        fill_mode='nearest',
        brightness_range=[0.8, 1.2], # Added brightness
        vertical_flip=False # Often not recommended for brain scans unless symmetric
    )
    # No augmentation for validation or test sets, only rescaling
    val_test_datagen = ImageDataGenerator(rescale=1./255)

    # Create data generators for batching and augmentation
    # Note: X_sm_tr and y_sm_tr are already loaded numpy arrays, no flow_from_directory here
    train_generator = train_datagen.flow(
        X_sm_tr, y_sm_tr, batch_size=BATCH_SIZE, shuffle=True, seed=RANDOM_SEED
    )
    validation_generator = val_test_datagen.flow(
        X_val, y_val, batch_size=BATCH_SIZE, shuffle=False, seed=RANDOM_SEED
    )

    # Construct the ensemble model
    m1 = construct_model1()
    m2 = construct_model2()

    inp = Input(IMAGE_SHAPE)
    sp1 = m1(inp)
    sp2 = m2(inp)
    w1_tensor = tf.constant([[0.5] * len(ds["classes"])], dtype=tf.float32)
    w2_tensor = tf.constant([[0.5] * len(ds["classes"])], dtype=tf.float32)
    wsp1 = Multiply()([sp1, w1_tensor])
    wsp2 = Multiply()([sp2, w2_tensor])
    out = Add(name="weighted_average")([wsp1, wsp2])

    ensemble = Model(inputs=inp, outputs=out, name=f"{ds['name']}_BrainMNet")
    ensemble.compile(optimizer='adam', loss='categorical_crossentropy',
                     metrics=[tf.keras.metrics.CategoricalAccuracy(name='categorical_accuracy')])

    model_filepath = f"{ds['name']}_last.keras"
    saver = SaveBestModel(filepath=model_filepath) # Pass filepath to callback
    early_stopping = EarlyStopping(monitor='val_categorical_accuracy', patience=15, restore_best_weights=True, mode='max', verbose=1) # Increased patience

    print(f"Starting training for {ds['name']} model...")
    history = ensemble.fit(
        train_generator,
        validation_data=validation_generator,
        epochs=EPOCHS,
        callbacks=[saver, early_stopping],
        verbose=2
    )
    print(f"Training for {ds['name']} model finished.")

    # Evaluation on the TEST set
    print(f"Evaluating {ds['name']} model on the test set...")
    loss, acc = ensemble.evaluate(X_te, y_te, verbose=0)
    print(f"Test Accuracy: {acc*100:.2f}%")

    y_pred = ensemble.predict(X_te)
    y_true = np.argmax(y_te, axis=1)
    y_pr = np.argmax(y_pred, axis=1)

    print(classification_report(y_true, y_pr, target_names=ds["classes"]))
    cm = confusion_matrix(y_true, y_pr)
    plt.figure(figsize=(8,6)) # Increased figure size for better readability
    sns.heatmap(cm, annot=True, fmt='d', cmap='Blues', xticklabels=ds['classes'], yticklabels=ds['classes'])
    plt.title(f"{ds['name']} Confusion Matrix - Test Set")
    plt.xlabel('Predicted Label')
    plt.ylabel('True Label')
    plt.tight_layout()
    plt.savefig(f"{ds['name']}_confusion_matrix.png")
    plt.close()

    ensemble.save(model_filepath)
    print(f"? Saved: {model_filepath}")