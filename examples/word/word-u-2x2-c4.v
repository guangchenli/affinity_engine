module word(input [1:0] A, input [1:0] B, input [3:0] C, output [4:0] R);
  assign R = A*B + C;
endmodule
