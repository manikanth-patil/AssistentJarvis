import tensorflow as tf
from pathlib import Path

source = Path("kanmani_wakeword.keras")
output = Path("/mnt/d/kanmani/app/src/main/assets/kanmani_wake_word.tflite")

print("Loading trained model...")
model = tf.keras.models.load_model(source)

print("Converting to TensorFlow Lite...")
converter = tf.lite.TFLiteConverter.from_keras_model(model)
tflite_model = converter.convert()

output.write_bytes(tflite_model)

print("\nConversion successful.")
print("Model file:", output)
print("Model size:", round(output.stat().st_size / 1024, 2), "KB")

print("\nChecking model input and output...")
interpreter = tf.lite.Interpreter(model_path=str(output))
interpreter.allocate_tensors()

for tensor in interpreter.get_input_details():
    print("INPUT:", tensor["shape"], tensor["dtype"])

for tensor in interpreter.get_output_details():
    print("OUTPUT:", tensor["shape"], tensor["dtype"])
